"""Safety Calendar: upcoming SHE events, Selangor public holidays and the 8am Executive digest.

Admins and Executives add, edit, delete and mark events Done; Users view. Safety Committee accounts
are refused by access.py like the other non-Red-Tag modules.

Public holidays come from Google's public "Holidays in Malaysia" calendar, keeping national days and
Selangor's. The feed misses Rulers' birthdays (11 Dec, the Sultan of Selangor's Birthday), so an
Executive adds those by hand as a "Public holiday" event, and can hide a feed holiday the factory works.

At 8am Malaysia time on working days (not Saturday, Sunday or a public holiday) every Executive with
phone notifications enabled gets one push listing today's open events. Quiet days send nothing.
A server that was down at 8am sends when it is back the same day; a day is never sent twice.
"""
import json
import logging
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

import reporting_alerts

LOG = logging.getLogger(__name__)
MALAYSIA = timezone(timedelta(hours=8))
PREFIX = '/api/safety-calendar'
CATEGORIES = ('gemba', 'training', 'monitoring', 'meeting', 'audit', 'other', 'holiday')
DIGEST_HOUR = 8
STATE = 'Selangor'
DEFAULT_FEED = ('https://calendar.google.com/calendar/ical/'
                'en.malaysia%23holiday%40group.v.calendar.google.com/public/basic.ics')
FEED_REFRESH = 24 * 60 * 60
TEXT_LIMITS = dict(title=120, section=200, participants=200, trainer=200, notes=1000)
DATE_RE = re.compile(r'20\d{2}-\d{2}-\d{2}')
TIME_RE = re.compile(r'([01]\d|2[0-3]):[0-5]\d')


def init(db):
    created = not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='calendar_events'").fetchone()
    db.executescript('''
        CREATE TABLE IF NOT EXISTS calendar_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_date TEXT NOT NULL,
            title TEXT NOT NULL,
            category TEXT NOT NULL,
            all_day INTEGER NOT NULL DEFAULT 0,
            start_time TEXT,
            end_time TEXT,
            section TEXT NOT NULL DEFAULT '',
            participants TEXT NOT NULL DEFAULT '',
            trainer TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            done INTEGER NOT NULL DEFAULT 0,
            series_id TEXT,
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS calendar_events_date ON calendar_events(event_date, start_time);
        CREATE INDEX IF NOT EXISTS calendar_events_series ON calendar_events(series_id, event_date);
        CREATE TABLE IF NOT EXISTS calendar_holidays (
            holiday_date TEXT NOT NULL,
            name TEXT NOT NULL,
            hidden INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (holiday_date, name));
        CREATE TABLE IF NOT EXISTS calendar_digests (
            day TEXT PRIMARY KEY, event_count INTEGER NOT NULL, sent_at INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS calendar_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS calendar_event_people (
            event_id INTEGER NOT NULL REFERENCES calendar_events(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            added_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            added_at INTEGER NOT NULL,
            PRIMARY KEY (event_id, user_id));
        CREATE INDEX IF NOT EXISTS calendar_event_people_user ON calendar_event_people(user_id);
        CREATE TABLE IF NOT EXISTS calendar_push_subscriptions (
            endpoint TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            subscription_json TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS calendar_person_reminders (
            day TEXT NOT NULL, user_id INTEGER NOT NULL, sent_at INTEGER NOT NULL, PRIMARY KEY (day, user_id));
    ''')
    if created:
        seed_december_2026(db)


# ---------- Dates ----------

def today(now=None):
    return datetime.fromtimestamp(now if now is not None else time.time(), MALAYSIA).date()


def parse_day(value, message='Choose a valid date.'):
    if not isinstance(value, str) or not DATE_RE.fullmatch(value):
        raise ValueError(message)
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise ValueError(message) from error


def holidays_on(db, day):
    """Observed public holidays on a day: feed holidays not hidden, plus manual holiday events."""
    key = day.isoformat()
    names = [r['name'] for r in db.execute('SELECT name FROM calendar_holidays WHERE holiday_date=? AND hidden=0', (key,))]
    names += [r['title'] for r in db.execute("SELECT title FROM calendar_events WHERE event_date=? AND category='holiday'", (key,))]
    return names


def working_day(db, day):
    return day.weekday() < 5 and not holidays_on(db, day)


def day_warning(db, day):
    names = holidays_on(db, day)
    if names:
        return f'Saved. {day.day} {day.strftime("%b")} is a public holiday ({names[0]}), so no morning alert goes out that day.'
    if day.weekday() >= 5:
        return f'Saved. {day.day} {day.strftime("%b")} is a {day.strftime("%A")}, so no morning alert goes out that day.'
    return ''


# ---------- Events ----------

def public_event(row):
    return dict(id=row['id'], date=row['event_date'], title=row['title'], category=row['category'],
                all_day=bool(row['all_day']), start_time=row['start_time'], end_time=row['end_time'],
                section=row['section'], participants=row['participants'], trainer=row['trainer'],
                notes=row['notes'], done=bool(row['done']), series_id=row['series_id'])


def clean_event(data, current=None):
    """Validate a full or partial event. Missing keys keep the current values when editing."""
    base = dict(current or {})
    if not isinstance(data, dict):
        raise ValueError('Invalid event.')
    value = {**base, **{k: v for k, v in data.items() if k in (
        'date', 'title', 'category', 'all_day', 'start_time', 'end_time', 'section', 'participants', 'trainer', 'notes', 'done')}}
    day = parse_day(value.get('date'), 'Choose the event date.')
    title = value.get('title')
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= TEXT_LIMITS['title']:
        raise ValueError('Give the event a title of up to 120 characters.')
    if value.get('category') not in CATEGORIES:
        raise ValueError('Choose a category.')
    holiday = value['category'] == 'holiday'
    all_day = holiday or value.get('all_day', False)
    if type(all_day) is not bool or type(value.get('done', False)) is not bool:
        raise ValueError('Invalid event options.')
    start, end = (None, None) if all_day else (value.get('start_time') or None, value.get('end_time') or None)
    for moment in (start, end):
        if moment is not None and (not isinstance(moment, str) or not TIME_RE.fullmatch(moment)):
            raise ValueError('Use a valid time.')
    if end and not start:
        raise ValueError('Add a start time before the end time.')
    if start and end and end <= start:
        raise ValueError('The end time must be after the start time.')
    out = dict(date=day.isoformat(), title=title.strip(), category=value['category'], all_day=all_day,
               start_time=start, end_time=end, done=False if holiday else value.get('done', False))
    for name in ('section', 'participants', 'trainer', 'notes'):
        text = value.get(name) or ''
        if not isinstance(text, str) or len(text) > TEXT_LIMITS[name]:
            raise ValueError(f'Keep {name} to {TEXT_LIMITS[name]} characters.')
        out[name] = '' if holiday and name != 'notes' else text.strip()
    return out


def insert(db, event, user_id, series_id=None, now=None):
    stamp = int(now if now is not None else time.time())
    cursor = db.execute(
        'INSERT INTO calendar_events(event_date,title,category,all_day,start_time,end_time,section,participants,'
        'trainer,notes,done,series_id,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (event['date'], event['title'], event['category'], int(event['all_day']), event['start_time'], event['end_time'],
         event['section'], event['participants'], event['trainer'], event['notes'], int(event['done']), series_id,
         user_id, stamp, stamp))
    return cursor.lastrowid


def row_values(row):
    return dict(date=row['event_date'], title=row['title'], category=row['category'], all_day=bool(row['all_day']),
                start_time=row['start_time'], end_time=row['end_time'], section=row['section'],
                participants=row['participants'], trainer=row['trainer'], notes=row['notes'], done=bool(row['done']))


def holidays_between(db, start, end):
    return [dict(date=r['holiday_date'], name=r['name'], hidden=bool(r['hidden'])) for r in db.execute(
        'SELECT * FROM calendar_holidays WHERE holiday_date>=? AND holiday_date<=? ORDER BY holiday_date,name',
        (start.isoformat(), end.isoformat()))]


def with_people(db, events):
    """Attach the people added to each event: [{id, name}], in the order they were added."""
    if not events:
        return events
    ids = [e['id'] for e in events]
    people = {}
    for r in db.execute(f'SELECT p.event_id,u.id,u.display_name FROM calendar_event_people p JOIN users u ON u.id=p.user_id '
                        f'WHERE p.event_id IN ({",".join("?" * len(ids))}) ORDER BY p.added_at,u.display_name', ids):
        people.setdefault(r['event_id'], []).append(dict(id=r['id'], name=r['display_name']))
    for e in events:
        e['people'] = people.get(e['id'], [])
    return events


def one_event(db, event_id):
    row = db.execute('SELECT * FROM calendar_events WHERE id=?', (event_id,)).fetchone()
    return with_people(db, [public_event(row)])[0] if row else None


def events_between(db, start, end):
    return with_people(db, [public_event(r) for r in db.execute(
        "SELECT * FROM calendar_events WHERE event_date>=? AND event_date<=? "
        "ORDER BY event_date, category!='holiday', all_day DESC, start_time IS NULL, start_time, id",
        (start.isoformat(), end.isoformat()))])


def editor(user):
    return user['role'] in ('admin', 'executive')


def people_manager(user):
    """Safety Committee adds people to events; Executives and Admins can too."""
    return user['role'] in ('admin', 'executive', 'safety_committee')


# ---------- People and their phone notices ----------

def short_day(key):
    day = date.fromisoformat(key)
    return f'{day.strftime("%a")} {day.day} {day.strftime("%b")}'


def event_when(event):
    when = short_day(event['date'])
    if event['start_time'] and not event['all_day']:
        when += ', ' + clock(event['start_time']) + (f'–{clock(event["end_time"])}' if event['end_time'] else '')
    return when


def notice(event, kind):
    """Phone notice for people on an event: added to it, or its date or time changed."""
    where = f' · {event["section"]}' if event['section'] else ''
    title = f"You're in: {event['title']}" if kind == 'added' else f"Updated: {event['title']}"
    body = (event_when(event) if kind == 'added' else 'Now ' + event_when(event)) + where
    return dict(title=title[:120], body=body, tag=f'she-calendar-event-{event["id"]}',
                url=f'/#/safety-calendar?date={event["date"]}')


def notify_people(db, user_ids, message):
    """Send in the background after the change is saved, so a slow phone service never delays the page."""
    if not user_ids or reporting_alerts.webpush is None:
        return
    path = db.execute('PRAGMA database_list').fetchone()[2]
    if path:
        reporting_alerts.WORKERS.submit(_send_people, path, list(user_ids), message)


def _send_people(db_path, user_ids, message):
    import sqlite3
    from contextlib import closing
    try:
        with closing(sqlite3.connect(db_path, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            reporting_alerts.send_to_users(db, 'calendar_push_subscriptions', user_ids, message)
    except Exception:
        LOG.exception('Safety Calendar notice failed for %s.', message.get('tag'))


def active_people(db):
    # Red Tag PIC accounts have no calendar, so they are not offered.
    return [dict(id=r['id'], name=r['display_name'], role=r['role']) for r in db.execute(
        "SELECT id,display_name,role FROM users WHERE active=1 AND role!='redtag_pic' ORDER BY display_name COLLATE NOCASE,id")]


def set_people(h, db, event_id, data, user):
    row = db.execute('SELECT * FROM calendar_events WHERE id=?', (event_id,)).fetchone()
    if not row:
        h.error_json(404, 'This event was deleted. Refresh the calendar.')
        return
    if row['category'] == 'holiday':
        raise ValueError('People cannot be added to a public holiday.')
    ids = data.get('user_ids')
    if not isinstance(ids, list) or len(ids) > 200 or any(type(i) is not int for i in ids):
        raise ValueError('Choose people from the list.')
    wanted = set(ids)
    active = {r['id'] for r in db.execute(
        f'SELECT id FROM users WHERE active=1 AND id IN ({",".join("?" * len(wanted)) or "NULL"})', list(wanted))}
    if active != wanted:
        raise ValueError('Some of those people are no longer active. Refresh and choose again.')
    current = {r['user_id'] for r in db.execute('SELECT user_id FROM calendar_event_people WHERE event_id=?', (event_id,))}
    added, removed = wanted - current, current - wanted
    stamp = int(time.time())
    db.executemany('INSERT INTO calendar_event_people VALUES(?,?,?,?)', [(event_id, i, user['id'], stamp) for i in sorted(added)])
    db.executemany('DELETE FROM calendar_event_people WHERE event_id=? AND user_id=?', [(event_id, i) for i in removed])
    db.commit()
    event = one_event(db, event_id)
    # Only upcoming events are worth a phone notice.
    if added and event['date'] >= today().isoformat() and not event['done']:
        notify_people(db, sorted(added), notice(event, 'added'))
    h.send_json(200, dict(event=event, added=sorted(added), removed=sorted(removed)))


def my_events(db, user, limit=5):
    rows = db.execute('SELECT e.* FROM calendar_events e JOIN calendar_event_people p ON p.event_id=e.id '
                      "WHERE p.user_id=? AND e.event_date>=? AND e.done=0 "
                      'ORDER BY e.event_date, e.all_day DESC, e.start_time IS NULL, e.start_time, e.id LIMIT ?',
                      (user['id'], today().isoformat(), limit))
    return with_people(db, [public_event(r) for r in rows])


def push_change(h, db, path, data, user):
    if path.endswith('/unsubscribe'):
        endpoint = data.get('endpoint')
        if not isinstance(endpoint, str):
            raise ValueError('Invalid subscription.')
        db.execute('DELETE FROM calendar_push_subscriptions WHERE user_id=? AND endpoint=?', (user['id'], endpoint))
        db.commit()
        h.send_json(200, dict(ok=True))
        return
    if not reporting_alerts.push_config(db)['enabled']:
        h.error_json(503, 'Phone notifications are not set up on the server yet.')
        return
    subscription = reporting_alerts.valid_subscription(data.get('subscription'))
    db.execute('INSERT INTO calendar_push_subscriptions VALUES(?,?,?) ON CONFLICT(endpoint) DO UPDATE SET '
               'user_id=excluded.user_id,subscription_json=excluded.subscription_json',
               (subscription['endpoint'], user['id'], json.dumps(subscription)))
    db.commit()
    h.send_json(201, dict(ok=True))


def get(h, db, path, user):
    if path == PREFIX + '/today':
        day = today()
        events = [e for e in events_between(db, day, day) if e['category'] != 'holiday']
        h.send_json(200, dict(date=day.isoformat(), events=events, holidays=holidays_on(db, day),
                              working_day=working_day(db, day)))
        return
    if path == PREFIX + '/mine':
        h.send_json(200, dict(events=my_events(db, user), today=today().isoformat()))
        return
    if path == PREFIX + '/push':
        h.send_json(200, reporting_alerts.push_config(db))
        return
    if path == PREFIX + '/people':
        if not people_manager(user):
            h.error_json(403, 'Only the Safety Committee, Executives and Admins add people to events.')
            return
        h.send_json(200, dict(people=active_people(db)))
        return
    if path != PREFIX:
        h.error_json(404, 'Not found.')
        return
    query = parse_qs(urlsplit(h.path).query)
    try:
        start = parse_day(query.get('from', [''])[0], 'Choose a valid date range.')
        end = parse_day(query.get('to', [''])[0], 'Choose a valid date range.')
        if end < start or (end - start).days > 62:
            raise ValueError('Choose a date range of up to 62 days.')
    except ValueError as error:
        h.error_json(400, str(error))
        return
    h.send_json(200, dict(events=events_between(db, start, end), holidays=holidays_between(db, start, end),
                          today=today().isoformat(), can_edit=editor(user),
                          can_add_people=people_manager(user), digest_hour=DIGEST_HOUR, state=STATE))


def change(h, db, path, method, data, user):
    try:
        if method == 'POST' and path in (PREFIX + '/push/subscribe', PREFIX + '/push/unsubscribe'):
            push_change(h, db, path, data, user)
            return
        if method == 'POST' and path == PREFIX + '/push/test':
            send_test(h, db, user)
            return
        match = re.fullmatch(PREFIX + r'/events/(\d+)/people', path)
        if match and method == 'PATCH':
            if not people_manager(user):
                h.error_json(403, 'Only the Safety Committee, Executives and Admins add people to events.')
                return
            set_people(h, db, int(match[1]), data, user)
            return
    except ValueError as error:
        h.error_json(400, str(error))
        return
    if not editor(user):
        h.error_json(403, 'Only Executives and Admins can change the Safety Calendar.')
        return
    try:
        if method == 'POST' and path == PREFIX + '/events':
            create(h, db, data, user)
            return
        match = re.fullmatch(PREFIX + r'/events/(\d+)', path)
        if match and method == 'PATCH':
            update(h, db, int(match[1]), data)
            return
        if match and method == 'DELETE':
            delete(h, db, int(match[1]), data)
            return
        match = re.fullmatch(PREFIX + r'/holidays/(20\d{2}-\d{2}-\d{2})', path)
        if match and method == 'PATCH':
            hide_holiday(h, db, match[1], data)
            return
    except ValueError as error:
        h.error_json(400, str(error))
        return
    h.error_json(404, 'Not found.')


def create(h, db, data, user):
    event = clean_event(data)
    repeat = data.get('repeat_until')
    days = [date.fromisoformat(event['date'])]
    series = None
    if repeat not in (None, ''):
        until = parse_day(repeat, 'Choose when the weekly repeat ends.')
        if until <= days[0] or (until - days[0]).days > 366:
            raise ValueError('A weekly repeat ends after the first date and within a year.')
        while days[-1] + timedelta(days=7) <= until:
            days.append(days[-1] + timedelta(days=7))
        series = f'series-{int(time.time() * 1000)}-{user["id"]}'
    ids = [insert(db, {**event, 'date': day.isoformat()}, user['id'], series) for day in days]
    db.commit()
    rows = db.execute(f'SELECT * FROM calendar_events WHERE id IN ({",".join("?" * len(ids))}) ORDER BY event_date', ids)
    warnings = [w for w in (day_warning(db, day) for day in days) if w] if event['category'] != 'holiday' else []
    h.send_json(201, dict(events=with_people(db, [public_event(r) for r in rows]), warnings=warnings[:3]))


def update(h, db, event_id, data):
    row = db.execute('SELECT * FROM calendar_events WHERE id=?', (event_id,)).fetchone()
    if not row:
        h.error_json(404, 'This event was deleted. Refresh the calendar.')
        return
    event = clean_event(data, row_values(row))
    db.execute('UPDATE calendar_events SET event_date=?,title=?,category=?,all_day=?,start_time=?,end_time=?,section=?,'
               'participants=?,trainer=?,notes=?,done=?,updated_at=? WHERE id=?',
               (event['date'], event['title'], event['category'], int(event['all_day']), event['start_time'],
                event['end_time'], event['section'], event['participants'], event['trainer'], event['notes'],
                int(event['done']), int(time.time()), event_id))
    db.commit()
    moved = event['date'] != row['event_date'] and event['category'] != 'holiday'
    warning = day_warning(db, date.fromisoformat(event['date'])) if moved else ''
    saved = one_event(db, event_id)
    if event['category'] == 'holiday':
        db.execute('DELETE FROM calendar_event_people WHERE event_id=?', (event_id,))
        db.commit()
        saved['people'] = []
    # People on the event hear about a new date or time, not about wording or Done changes.
    retimed = (event['date'], event['start_time'], event['end_time']) != (row['event_date'], row['start_time'], row['end_time'])
    if retimed and saved['people'] and not saved['done'] and saved['date'] >= today().isoformat():
        notify_people(db, [p['id'] for p in saved['people']], notice(saved, 'updated'))
    h.send_json(200, dict(event=saved, warnings=[warning] if warning else []))


def delete(h, db, event_id, data):
    row = db.execute('SELECT * FROM calendar_events WHERE id=?', (event_id,)).fetchone()
    if not row:
        h.send_json(200, dict(deleted=[]))  # already gone: the outcome the user wanted
        return
    scope = data.get('scope', 'one')
    if scope not in ('one', 'following'):
        raise ValueError('Choose which events to delete.')
    if scope == 'following' and row['series_id']:
        ids = [r['id'] for r in db.execute('SELECT id FROM calendar_events WHERE series_id=? AND event_date>=?',
                                           (row['series_id'], row['event_date']))]
    else:
        ids = [event_id]
    db.execute(f'DELETE FROM calendar_events WHERE id IN ({",".join("?" * len(ids))})', ids)
    db.commit()
    h.send_json(200, dict(deleted=ids))


def hide_holiday(h, db, day, data):
    name, hidden = data.get('name'), data.get('hidden')
    if not isinstance(name, str) or type(hidden) is not bool:
        raise ValueError('Choose a holiday.')
    cursor = db.execute('UPDATE calendar_holidays SET hidden=? WHERE holiday_date=? AND name=?', (int(hidden), day, name))
    if cursor.rowcount != 1:
        h.error_json(404, 'Holiday not found.')
        return
    db.commit()
    h.send_json(200, dict(date=day, name=name, hidden=hidden))


# ---------- Public holiday feed ----------

def parse_holidays(text, state=STATE):
    """National and `state` public holidays from an iCalendar feed: (date, name) pairs."""
    lines = []
    for raw in text.replace('\r\n', '\n').split('\n'):
        if raw.startswith((' ', '\t')) and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    found, event = set(), None
    for line in lines:
        if line == 'BEGIN:VEVENT':
            event = {}
        elif line == 'END:VEVENT' and event is not None:
            when, name, note = event.get('DTSTART', ''), event.get('SUMMARY', ''), event.get('DESCRIPTION', '')
            note = note.replace('\\,', ',').replace('\\n', '\n').split('\n')[0].strip()
            observed = note == 'Public holiday' or (
                note.startswith('Public holiday in ') and state in [s.strip() for s in note[18:].split(',')])
            if observed and re.fullmatch(r'\d{8}', when) and name:
                name = re.sub(r'\s*\(regional holiday\)$', '', name.replace('\\,', ',')).strip()
                found.add((f'{when[:4]}-{when[4:6]}-{when[6:]}', name[:120]))
            event = None
        elif event is not None and ':' in line:
            key, value = line.split(':', 1)
            event[key.split(';', 1)[0]] = value
    return sorted(found)


def store_holidays(db, holidays):
    """Replace feed holidays, keeping the hidden choice for any that remain."""
    if not holidays:
        return 0
    hidden = {(r['holiday_date'], r['name']) for r in db.execute('SELECT * FROM calendar_holidays WHERE hidden=1')}
    db.execute('DELETE FROM calendar_holidays')
    db.executemany('INSERT INTO calendar_holidays VALUES(?,?,?)',
                   [(day, name, int((day, name) in hidden)) for day, name in holidays])
    db.execute("INSERT INTO calendar_meta VALUES('holidays_fetched_at',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (str(int(time.time())),))
    db.commit()
    return len(holidays)


def feed_url():
    return os.environ.get('SHE_HOLIDAY_FEED_URL', DEFAULT_FEED).strip()


def fetch_holidays(url):
    request = Request(url, headers={'User-Agent': 'SHE-Digital-Calendar/1.0'})
    with urlopen(request, timeout=20) as response:
        body = response.read(3_000_001)
    if len(body) > 3_000_000:
        raise ValueError('Holiday feed too large.')
    return parse_holidays(body.decode('utf-8', 'replace'))


def refresh_holidays(db, fetch=fetch_holidays, now=None):
    url = feed_url()
    if url.lower() in ('', 'off'):
        return False
    row = db.execute("SELECT value FROM calendar_meta WHERE key='holidays_fetched_at'").fetchone()
    if row and (now if now is not None else time.time()) - int(row['value']) < FEED_REFRESH:
        return False
    try:
        return store_holidays(db, fetch(url)) > 0
    except Exception:
        LOG.warning('Public holiday feed refresh failed; keeping the saved holidays.')
        return False


# ---------- 8am digest ----------

def clock(value):
    hour, minute = map(int, value.split(':'))
    suffix = 'am' if hour < 12 else 'pm'
    hour = hour % 12 or 12
    return f'{hour}{suffix}' if minute == 0 else f'{hour}:{minute:02d}{suffix}'


def digest_message(day, events):
    shown = [f'{clock(e["start_time"]) + " " if e["start_time"] else ""}{e["title"]}' for e in events[:3]]
    if len(events) > 3:
        shown.append(f'+{len(events) - 3} more')
    return dict(title=f"Today's SHE events ({len(events)})", body='\n'.join(shown),
                tag=f'she-calendar-{day.isoformat()}', url=f'/#/safety-calendar?date={day.isoformat()}')


def run_digest(db, now=None, send=None):
    """Send today's digest once, from 8am on a working day. Returns the message sent, or None."""
    moment = datetime.fromtimestamp(now if now is not None else time.time(), MALAYSIA)
    day = moment.date()
    if moment.hour < DIGEST_HOUR or db.execute('SELECT 1 FROM calendar_digests WHERE day=?', (day.isoformat(),)).fetchone():
        return None
    events = [] if not working_day(db, day) else [
        e for e in events_between(db, day, day) if e['category'] != 'holiday' and not e['done']]
    # Claim the day first so two processes or a crash after sending never send it twice.
    claimed = db.execute('INSERT OR IGNORE INTO calendar_digests VALUES(?,?,?)',
                         (day.isoformat(), len(events), int(moment.timestamp()))).rowcount
    db.commit()
    if not claimed or not events:
        return None
    message = digest_message(day, events)
    (send or (lambda m: broadcast(db, m, roles=('executive',))))(message)
    return message


def broadcast(db, message, roles=None):
    """Push to every active account's phones, or only these roles. Phones with Event notifications on
    (My Account) are used; an account with none falls back to its Report to SHE alert phones, so each
    account is reached once per phone whichever switch it turned on. Returns delivery counts."""
    who = "u.active=1 AND u.role!='redtag_pic'" + ('' if roles is None else " AND u.role IN (%s)" % ','.join(
        f"'{r}'" for r in roles if r in ('admin', 'executive', 'user', 'safety_committee')))
    first = reporting_alerts.deliver(db, 'calendar_push_subscriptions', who, (), message)
    second = reporting_alerts.deliver(db, 'reporting_push_subscriptions', who + ' AND NOT EXISTS '
                                      '(SELECT 1 FROM calendar_push_subscriptions c WHERE c.user_id=u.id)', (), message)
    return {k: first[k] + second[k] for k in first}


def send_test(h, db, user):
    """Admin developer check: send a test notification to every phone now and report what happened."""
    if user['role'] != 'admin':
        h.error_json(403, 'Only Admins send test notifications.')
        return
    config = reporting_alerts.push_config(db)
    if not config['enabled']:
        h.error_json(503, config.get('reason') or 'Phone notifications are not set up on the server yet.')
        return
    accounts = db.execute('SELECT COUNT(DISTINCT u.id) FROM users u WHERE u.active=1 AND (u.id IN '
                          '(SELECT user_id FROM calendar_push_subscriptions) OR u.id IN '
                          '(SELECT user_id FROM reporting_push_subscriptions))').fetchone()[0]
    stamp = datetime.now(MALAYSIA).strftime('%I:%M %p').lstrip('0').lower()
    counts = broadcast(db, dict(title='SHE Digital test notification',
                                body=f'Sent by {user["display_name"]} at {stamp}. Phone notifications are working.',
                                tag=f'she-test-{int(time.time())}', url='/#/account'))
    h.send_json(200, dict(accounts=accounts, **counts))


def start(database, stop):
    """Run the scheduler beside the web server (deployed startup only, not test servers)."""
    worker = threading.Thread(target=run_scheduler, args=(database, stop), name='she-safety-calendar', daemon=True)
    worker.start()
    return worker


def run_person_reminders(db, now=None, send=None):
    """From 8am every day, each person on today's open events gets one reminder listing them.
    Weekends and holidays included: they are attending. Returns {user_id: message}."""
    moment = datetime.fromtimestamp(now if now is not None else time.time(), MALAYSIA)
    day = moment.date().isoformat()
    if moment.hour < DIGEST_HOUR:
        return {}
    rows = db.execute("SELECT p.user_id,e.* FROM calendar_event_people p JOIN calendar_events e ON e.id=p.event_id "
                      "JOIN users u ON u.id=p.user_id WHERE e.event_date=? AND e.done=0 AND e.category!='holiday' AND u.active=1 "
                      "AND NOT EXISTS (SELECT 1 FROM calendar_person_reminders r WHERE r.day=? AND r.user_id=p.user_id) "
                      "ORDER BY p.user_id, e.all_day DESC, e.start_time IS NULL, e.start_time, e.id", (day, day)).fetchall()
    people = {}
    for r in rows:
        people.setdefault(r['user_id'], []).append(public_event(r))
    sent = {}
    for user_id, events in people.items():
        if not db.execute('INSERT OR IGNORE INTO calendar_person_reminders VALUES(?,?,?)',
                          (day, user_id, int(moment.timestamp()))).rowcount:
            continue
        db.commit()
        message = digest_message(moment.date(), events)
        message.update(title=f"Today you're in {len(events)} SHE event{'s' if len(events) != 1 else ''}",
                       tag=f'she-calendar-mine-{day}')
        (send or (lambda m, u=user_id: reporting_alerts.send_to_users(db, 'calendar_push_subscriptions', [u], m)))(message)
        sent[user_id] = message
    return sent


def run_scheduler(database, stop, interval=60):
    """Background loop: refresh holidays daily and send the morning digest. The first check runs a few
    seconds after startup, so a server that stops straight away never touches the database."""
    wait = 5
    while not stop.wait(wait):
        wait = interval
        try:
            with database() as db:
                refresh_holidays(db)
                run_digest(db)
                run_person_reminders(db)
        except Exception:
            LOG.exception('Safety Calendar scheduler failed; retrying.')


# ---------- December 2026 board import (once, on a new installation) ----------

DECEMBER_2026 = [
    # date, title, category, start, end, section, participants, trainer, done
    ('2026-12-01', 'SPKA Panel Installation by Ansa Digital S/B', 'other', '09:30', None, '', '', 'Ansa Digital S/B', True),
    ('2026-12-01', 'Redtag Gemba', 'gemba', '11:00', None, 'FG, Mold Storage, MF', '', '', True),
    ('2026-12-03', 'Air Leak Gemba', 'gemba', '12:00', None, 'FG / MF', '', '', True),
    ('2026-12-03', 'Legal & EIA Training and Workshop', 'training', '09:00', '17:00', '', 'All Staff', 'En Khairi', True),
    ('2026-12-07', 'Air Stack Emission Monitoring at Chimney', 'monitoring', '08:30', None, 'Latex', '', 'Envichem Eng. S/B', False),
    ('2026-12-08', 'Redtag Gemba', 'gemba', '10:45', None, 'FC', '', '', False),
    ('2026-12-10', 'Air Leak Gemba', 'gemba', '11:30', None, 'FC', '', '', False),
    ('2026-12-10', 'Scheduled Waste Management Training', 'training', '09:00', None, '', 'Waste Mgt. Team & PIC Section', 'Sara & Adnan', False),
    ('2026-12-11', "Sultan of Selangor's Birthday", 'holiday', None, None, '', '', '', False),
    ('2026-12-15', 'Redtag Gemba', 'gemba', '11:00', None, 'RM / RMS', '', '', False),
    ('2026-12-15', 'Dojo Training', 'training', None, None, 'MF', '', '', False),
    ('2026-12-16', 'Dojo Training', 'training', None, None, 'RND, Acc, HR, MMO', '', '', False),
    ('2026-12-17', 'Air Leak Gemba', 'gemba', '12:00', None, 'RM', '', '', False),
    ('2026-12-17', 'Health Screening', 'monitoring', None, None, 'Office', '', '', False),
    ('2026-12-18', 'Audiometric Testing', 'monitoring', None, None, '', '', '', False),
    ('2026-12-21', 'Internal Audit', 'audit', None, None, '', '', '', False),
    ('2026-12-22', 'Internal Audit', 'audit', None, None, '', '', '', False),
    ('2026-12-22', 'Redtag Gemba', 'gemba', '11:00', None, 'MM / Maint. / LM', '', '', False),
    ('2026-12-23', 'Internal Audit', 'audit', None, None, '', '', '', False),
    ('2026-12-24', 'Internal Audit', 'audit', None, None, '', '', '', False),
    ('2026-12-24', 'Air Leak Gemba', 'gemba', '12:00', None, 'MM / Maint. / LM', '', '', False),
    ('2026-12-25', 'E-SWIS → NRCEP', 'other', None, None, '', '', '', False),
    ('2026-12-28', 'First Aid Refresher Training', 'training', None, None, '', '', '', False),
    ('2026-12-31', 'SHC Meeting Q4/26', 'meeting', None, None, '', '', '', False),
]


def seed_december_2026(db):
    """Load the SHE whiteboard and activity sheet for December 2026 into a new calendar."""
    if os.environ.get('SHE_CALENDAR_SEED', '1') == '0':
        return
    stamp = int(time.time())
    for day, title, category, start, end, section, participants, trainer, done in DECEMBER_2026:
        insert(db, dict(date=day, title=title, category=category, all_day=category == 'holiday' or start is None,
                        start_time=start, end_time=end, section=section, participants=participants,
                        trainer=trainer, notes='', done=done), None, now=stamp)
    for day in ('2026-12-02', '2026-12-09', '2026-12-16', '2026-12-23', '2026-12-30'):
        insert(db, dict(date=day, title='SDY Gemba', category='gemba', all_day=True, start_time=None, end_time=None,
                        section='', participants='', trainer='', notes='', done=day < '2026-12-07'),
               None, series_id='series-sdy-gemba-2026-12', now=stamp)
