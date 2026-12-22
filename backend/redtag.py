"""Safety committee genba findings, master data, evidence and printing."""
import base64
import binascii
import csv
import html
import hashlib
import access
import she_statistics
import io
import json
import os
import re
import sqlite3
import time
from datetime import date, datetime, timezone, timedelta
from urllib.parse import parse_qs, urlsplit
from qrcodegen import QrCode

TZ = timezone(timedelta(hours=8))
DEFAULT_SECTIONS = [
    ('FG Store', ['Fareez', 'Shahrul', 'Chandran']),
    ('Mould/Jig Storage', ['Radzi']), ('Mini Forming', ['Abu', 'Nagen']),
    ('Floor Carpet', ['Abu', 'Nagen']), ('Roll Making', ['Jafri', 'MD Fauzi']),
    ('Raw Material Store', ['Yusof', 'Kamrul']), ('Maintenance', ['Shahmy']),
    ('Mould Maker', ['Syukry']), ('Luggage Mat', ['Rohaidzat', 'Azhar']), ('Macro', ['Aman'])]
# SSFM Finding Status board (morning market): template columns, in order, and the SHE sections each one counts.
SSFM_COLUMNS = [('FG', ('FG Store',)), ('Mold/ CF Storage', ('Mould/Jig Storage', 'Mold/CF Storage', 'CF Storage')),
                ('MF', ('Mini Forming',)), ('FC', ('Floor Carpet',)), ('RM', ('Roll Making',)), ('RMS', ('Raw Material Store',)),
                ('MM', ('Mould Maker',)), ('MAINT', ('Maintenance',)), ('LM', ('Luggage Mat',)), ('CANTEEN', ('Canteen',)), ('MACRO', ('Macro',))]
# Type of stop and Rank choices. Admins and executives edit them in Red tag lists; these are the starting lists.
DEFAULT_STOPS = [dict(code='STOP 1', title='Caught by Machine'), dict(code='STOP 2', title='Caught by heavy object'),
                 dict(code='STOP 3', title='Contact with Moving vehicle'), dict(code='STOP 4', title='Fall from different height level'),
                 dict(code='STOP 5', title='Electrocution'), dict(code='STOP 6', title='Fire, contact with sharp, hot object, etc.'),
                 dict(code='5S', title='Housekeeping (sort, set in order, shine)')]
DEFAULT_RANKS = [dict(code='A', title='Serious accident risk', note='May cause disability or permanent injury.'),
                 dict(code='B', title='Medical treatment risk', note='May cause injury requiring medical leave.'),
                 dict(code='C', title='Minor injury risk', note='Light injury or unsafe condition with low severity.'),
                 dict(code='5S', title='Housekeeping', note='A 5S issue with no direct injury risk.')]
STATUSES = ('Open', 'In progress', 'Action taken · awaiting review', 'Resolved', 'Closed')

OLD_QR_CUTOFF = int(datetime(2026, 12, 5, tzinfo=TZ).timestamp())


def init(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS redtag_settings (
            id INTEGER PRIMARY KEY CHECK(id=1), sections_json TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS redtag_findings (
            id INTEGER PRIMARY KEY AUTOINCREMENT, red_tag_id TEXT UNIQUE NOT NULL,
            user_id INTEGER NOT NULL REFERENCES users(id), finding_date TEXT NOT NULL,
            section TEXT NOT NULL, pic TEXT NOT NULL, machine TEXT NOT NULL, hazard TEXT NOT NULL,
            type_of_stop TEXT NOT NULL, rank TEXT NOT NULL, recommendation TEXT NOT NULL,
            status TEXT NOT NULL, issued_by TEXT NOT NULL, photo BLOB NOT NULL, photo_mime TEXT NOT NULL,
            request_key TEXT UNIQUE NOT NULL, request_json TEXT NOT NULL,
            revision INTEGER NOT NULL DEFAULT 1, created_at INTEGER NOT NULL,
            printed_at INTEGER, printed_by TEXT);
        CREATE INDEX IF NOT EXISTS redtag_date ON redtag_findings(finding_date,id);
        CREATE TABLE IF NOT EXISTS redtag_deletions (
            finding_id INTEGER PRIMARY KEY, red_tag_id TEXT UNIQUE NOT NULL,
            request_key TEXT UNIQUE NOT NULL, deleted_by INTEGER NOT NULL REFERENCES users(id),
            deleted_at INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS redtag_updates (
            id INTEGER PRIMARY KEY AUTOINCREMENT, finding_id INTEGER NOT NULL REFERENCES redtag_findings(id),
            actor TEXT NOT NULL, status TEXT NOT NULL, note TEXT NOT NULL, created_at INTEGER NOT NULL);
    ''')
    # Extra evidence beyond the cover photo (redtag_findings.photo) and each update's first after photo
    # (redtag_updates.after_photo): more photos and one short video, for the finding (stage 'before')
    # or for an update (stage 'after').
    db.execute('''CREATE TABLE IF NOT EXISTS redtag_media (
        id INTEGER PRIMARY KEY AUTOINCREMENT, finding_id INTEGER NOT NULL REFERENCES redtag_findings(id),
        update_id INTEGER REFERENCES redtag_updates(id), stage TEXT NOT NULL, kind TEXT NOT NULL,
        mime TEXT NOT NULL, data BLOB NOT NULL, position INTEGER NOT NULL, created_at INTEGER NOT NULL)''')
    db.execute('CREATE INDEX IF NOT EXISTS redtag_media_finding ON redtag_media(finding_id,update_id,position)')
    db.execute('''CREATE TABLE IF NOT EXISTS redtag_pic_accounts (
        section TEXT NOT NULL, pic TEXT NOT NULL, user_id INTEGER NOT NULL REFERENCES users(id),
        PRIMARY KEY(section,pic))''')
    for table, column, definition in [('redtag_findings', 'assigned_user_id', 'INTEGER REFERENCES users(id)'), ('redtag_findings', 'return_note', 'TEXT'),
                                      ('redtag_updates', 'after_photo', 'BLOB'), ('redtag_updates', 'after_mime', 'TEXT'),
                                      ('redtag_settings', 'stops_json', 'TEXT'), ('redtag_settings', 'ranks_json', 'TEXT')]:
        if column not in {row['name'] for row in db.execute('PRAGMA table_info(' + table + ')')}:
            db.execute('ALTER TABLE ' + table + ' ADD COLUMN ' + column + ' ' + definition)
    db.execute('INSERT OR IGNORE INTO redtag_settings(id,sections_json) VALUES(1,?)',
               (json.dumps([dict(name=n, pics=p) for n, p in DEFAULT_SECTIONS]),))
    db.execute('CREATE TABLE IF NOT EXISTS redtag_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
    if not db.execute("SELECT 1 FROM redtag_meta WHERE key='requeue_old_qr'").fetchone():
        # Tags printed before the no-sign-in QR (up to the end of 4 Dec 2026) carry a QR that asks
        # for a login. Open ones go back into the print queue once so they can be reprinted.
        db.execute("UPDATE redtag_findings SET printed_at=NULL,printed_by=NULL WHERE printed_at IS NOT NULL AND printed_at<? "
                   "AND status NOT IN ('Resolved','Closed')", (OLD_QR_CUTOFF,))
        db.execute("INSERT INTO redtag_meta(key,value) VALUES('requeue_old_qr',?)", (str(int(time.time())),))
    # Issue by names the account that raised the tag; AppSheet imports have none, so it stays blank.
    db.execute("UPDATE redtag_findings SET issued_by='' WHERE issued_by='AppSheet' AND request_key LIKE 'appsheet-%'")

def date_key(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise ValueError('Choose a valid finding date.')
    date.fromisoformat(value)
    return value

def pic_only(user):
    return user['role'] == access.PIC_ROLE


def same(value):
    return re.sub(r'\s+', ' ', value.strip()).casefold()


def section_keys(db):
    """Old section spellings (from AppSheet and the SSFM board) -> the listed section they belong to.
    A name that is itself in Red tag lists always stands for its own section."""
    import appsheet_redtag
    names = json.loads(db.execute('SELECT sections_json FROM redtag_settings WHERE id=1').fetchone()[0])
    current = {same(s['name']) for s in names}
    found = {old: same(new) for old, new in appsheet_redtag.SECTION_ALIASES.items() if same(new) in current}
    for _, group in SSFM_COLUMNS:
        here = [same(name) for name in group if same(name) in current]
        if len(here) == 1:
            found.update((same(name), here[0]) for name in group)
    return {old: new for old, new in found.items() if old not in current}


def in_name(row, section, pairs):
    """Is one of these (section, PIC) pairs on the tag? Tags can name several PICs, as in Abu/Nagen."""
    return any((section, same(name)) in pairs for name in [row['pic'], *row['pic'].split('/')])


def pic_scope(db, user):
    """The (section, PIC name) pairs linked to an account, and the sections they cover."""
    pairs = {(same(r['section']), same(r['pic'])) for r in db.execute('SELECT section,pic FROM redtag_pic_accounts WHERE user_id=?', (user['id'],))}
    return pairs, {section for section, _ in pairs}


def pic_rows(db, user, history=False):
    """A PIC account's open tags, or its closed ones for History: the PIC's own name first, then the rest of their sections; newest first."""
    pairs, sections = pic_scope(db, user)
    aliases = section_keys(db)
    section = lambda r: aliases.get(same(r['section']), same(r['section']))
    keys = [r for r in db.execute('SELECT id,section,pic,status,finding_date,assigned_user_id FROM redtag_findings')
            if (r['status'] in ('Resolved', 'Closed')) == history and (r['assigned_user_id'] == user['id'] or section(r) in sections)]
    mine = {r['id'] for r in keys if r['assigned_user_id'] == user['id'] or in_name(r, section(r), pairs)}
    keys.sort(key=lambda r: (r['finding_date'], r['id']), reverse=True)
    if history:
        keys = keys[:500]  # the newest closed tags, whoever's they are
    keys.sort(key=lambda r: r['id'] not in mine)
    ids = [r['id'] for r in keys[:500]]
    found = {r['id']: r for r in db.execute('SELECT * FROM redtag_findings WHERE id IN (' + ','.join('?' * len(ids)) + ')', ids)}
    return [dict(row, mine=row['id'] in mine) for row in listed(db, [found[i] for i in ids])]


def link_account(db, user_id, links):
    """Give an account exactly these PIC names, and their unresolved red tags. A name already linked to someone else is refused."""
    listed_pairs = {(s['name'], p) for s in settings(db)['sections'] for p in s['pics']}
    if not isinstance(links, list) or len(links) > 300 or any(not isinstance(x, dict) for x in links):
        raise ValueError('Choose PIC names from the list.')
    pairs = [(x.get('section'), x.get('pic')) for x in links]
    if any(not isinstance(v, str) for pair in pairs for v in pair) or not set(pairs) <= listed_pairs:
        raise ValueError('The section/PIC list changed. Reopen this account and choose again.')
    before = {(r['section'], r['pic']) for r in db.execute('SELECT section,pic FROM redtag_pic_accounts WHERE user_id=?', (user_id,))}
    if set(pairs) == before:
        return
    for section, pic in set(pairs):
        owner = db.execute('SELECT u.display_name FROM redtag_pic_accounts a JOIN users u ON u.id=a.user_id WHERE a.section=? AND a.pic=? AND a.user_id!=?',
                           (section, pic, user_id)).fetchone()
        if owner:
            raise ValueError(f"{pic} in {section} is already linked to {owner['display_name']}. Change it in Red tag lists first.")
    db.execute('DELETE FROM redtag_pic_accounts WHERE user_id=?', (user_id,))
    db.executemany('INSERT INTO redtag_pic_accounts(section,pic,user_id) VALUES(?,?,?)', [(s, p, user_id) for s, p in set(pairs)])
    for section, pic in before | set(pairs):
        owner_id = user_id if (section, pic) in pairs else None
        db.execute("UPDATE redtag_findings SET assigned_user_id=?,revision=revision+1 WHERE section=? AND pic=? AND status NOT IN ('Resolved','Closed') AND assigned_user_id IS NOT ?",
                   (owner_id, section, pic, owner_id))
    # An open Red tag lists window must reload rather than save its older links over these.
    db.execute('UPDATE redtag_settings SET revision=revision+1 WHERE id=1')


def settings(db, user=None):
    row = db.execute('SELECT * FROM redtag_settings WHERE id=1').fetchone()
    result = dict(sections=json.loads(row['sections_json']), revision=row['revision'],
                  stops=json.loads(row['stops_json']) if row['stops_json'] else DEFAULT_STOPS,
                  ranks=json.loads(row['ranks_json']) if row['ranks_json'] else DEFAULT_RANKS,
                  assignments=[dict(r) for r in db.execute('SELECT * FROM redtag_pic_accounts')])
    if user and pic_only(user):
        _, sections = pic_scope(db, user)
        result['sections'] = [s for s in result['sections'] if same(s['name']) in sections]
        result['assignments'] = [a for a in result['assignments'] if a['user_id'] == user['id']]
    if user and user['role'] in ('admin', 'executive'):
        result['accounts'] = [dict(id=u['id'], name=u['display_name'], username=u['username']) for u in db.execute('SELECT * FROM users WHERE active=1')
                              if set(access.features(u)) & {'red-tag', 'red-tag-pic'}]
    return result

def choice_list(value, label, limit, with_note=False):
    """A Type of stop or Rank list from Red tag lists: unique short codes, each with a title (and, for Rank, a note)."""
    if not isinstance(value, list) or not 1 <= len(value) <= limit:
        raise ValueError(f'Keep between 1 and {limit} {label} options.')
    clean, codes = [], set()
    for item in value:
        if not isinstance(item, dict): raise ValueError(f'Invalid {label} option.')
        code, title, note = item.get('code'), item.get('title'), item.get('note', '')
        if not isinstance(code, str) or not 1 <= len(code.strip()) <= 20 or code.strip().casefold() in codes:
            raise ValueError(f'Each {label} option needs a unique code of up to 20 characters.')
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 120:
            raise ValueError(f'Each {label} option needs a name of up to 120 characters.')
        if not isinstance(note, str) or len(note.strip()) > 200:
            raise ValueError(f'Keep {label} descriptions to 200 characters.')
        codes.add(code.strip().casefold())
        clean.append(dict(code=code.strip(), title=title.strip(), **({'note': note.strip()} if with_note else {})))
    return clean

def finding(row):
    return {k: row[k] for k in row.keys() if k not in ('photo', 'photo_mime', 'request_key', 'request_json')}

def latest_action_photo(db, finding_id):
    update = db.execute('SELECT id FROM redtag_updates WHERE finding_id=? AND after_photo IS NOT NULL ORDER BY id DESC LIMIT 1', (finding_id,)).fetchone()
    return f"/api/red-tags/{finding_id}/updates/{update['id']}/photo" if update else ''


def monthly(db, month):
    """Open/closed red tags per SSFM column for one month (by finding date), with that column's gemba dates."""
    if not isinstance(month, str) or not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month):
        raise ValueError('Choose a valid month.')
    lookup = {name.casefold(): label for label, names in SSFM_COLUMNS for name in names}
    columns = {label: dict(label=label, sections=[], dates=set(), open=0, close=0, tags=[]) for label, _ in SSFM_COLUMNS}
    for row in db.execute("SELECT id,red_tag_id,section,pic,hazard,rank,finding_date,status FROM redtag_findings WHERE substr(finding_date,1,7)=? ORDER BY finding_date,id", (month,)):
        label = lookup.get(row['section'].strip().casefold(), row['section'].strip())
        column = columns.setdefault(label, dict(label=label, sections=[], dates=set(), open=0, close=0, tags=[]))
        column['tags'].append(dict(id=row['id'], red_tag_id=row['red_tag_id'], finding_date=row['finding_date'], status=row['status'],
                                   pic=row['pic'], rank=row['rank'], hazard=row['hazard'][:160]))
        if row['section'] not in column['sections']:
            column['sections'].append(row['section'])
        column['dates'].add(row['finding_date'])
        column['close' if row['status'] in ('Resolved', 'Closed') else 'open'] += 1
    result = [dict(c, dates=sorted(c['dates'])) for c in columns.values()]
    return dict(month=month, columns=result, open=sum(c['open'] for c in result), close=sum(c['close'] for c in result))


def imported(db, ids):
    """AppSheet import links by finding id: {id: {'record_key', 'synced_at'}}. Empty before the import ever ran."""
    ids = [int(i) for i in ids]
    found = {}
    try:
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            for row in db.execute(f"SELECT finding_id,record_key,MAX(synced_at) AS synced_at FROM redtag_appsheet_links WHERE finding_id IN ({','.join('?' * len(chunk))}) GROUP BY finding_id", chunk):
                found[row['finding_id']] = dict(record_key=row['record_key'], synced_at=row['synced_at'])
    except sqlite3.OperationalError:
        return {}
    return found


def listed(db, rows):
    source = imported(db, [r['id'] for r in rows])
    return [dict(finding(r), after_url=latest_action_photo(db, r['id']), imported=r['id'] in source,
                 imported_at=source.get(r['id'], {}).get('synced_at')) for r in rows]


def send_bytes(h, content, mime, filename=None, frameable=False, ranges=False):
    # Videos are served in byte ranges: iPhone Safari will not play a video without them.
    part = re.fullmatch(r'bytes=(\d*)-(\d*)', h.headers.get('Range', '')) if ranges else None
    if part and (part[1] or part[2]):
        size = len(content)
        start, end = (int(part[1]), int(part[2]) if part[2] else size - 1) if part[1] else (max(0, size - int(part[2])), size - 1)
        end = min(end, size - 1)
        if start >= size or start > end:
            h.send_response(416)
            h.send_header('Content-Range', 'bytes */' + str(size))
            h.send_header('Content-Length', '0')
            h.security_headers()
            h.end_headers()
            return
        h.send_response(206)
        h.send_header('Content-Range', 'bytes %d-%d/%d' % (start, end, size))
        content = content[start:end + 1]
    else:
        h.send_response(200)
    if ranges:
        h.send_header('Accept-Ranges', 'bytes')
    h.send_header('Content-Type', mime)
    h.send_header('Content-Length', str(len(content)))
    h.send_header('Cache-Control', 'no-store')
    if filename:
        h.send_header('Content-Disposition', 'attachment; filename="' + filename + '"')
    if frameable:
        # The print sheet opens inside the app's own print popup, so only this page may be framed, by SHE itself.
        h.send_header('X-Content-Type-Options', 'nosniff')
        h.send_header('X-Frame-Options', 'SAMEORIGIN')
        h.send_header('Referrer-Policy', 'no-referrer')
        h.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'self'; base-uri 'self'; form-action 'self'")
    else:
        h.security_headers()
    h.end_headers()
    h.wfile.write(content)

def can_view(db, row, user):
    if pic_only(user):
        section = same(row['section'])
        if section_keys(db).get(section, section) in pic_scope(db, user)[1]:
            return True
    return 'red-tag' in access.features(user) or row['assigned_user_id'] == user['id']

def get(h, db, path, user):
    try:
        if path in ('/api/red-tags/statistics','/api/red-tags/statistics/records'):
            she_statistics.get(h, db, user, 'red-tag')
            return
        if path == '/api/red-tags/settings':
            h.send_json(200, settings(db, user))
            return
        action_photo = re.fullmatch(r'/api/red-tags/(\d+)/updates/(\d+)/photo', path)
        if action_photo:
            parent = db.execute('SELECT * FROM redtag_findings WHERE id=?', (int(action_photo[1]),)).fetchone()
            photo = db.execute('SELECT after_photo,after_mime FROM redtag_updates WHERE id=? AND finding_id=?',
                               (int(action_photo[2]), int(action_photo[1]))).fetchone()
            if not parent or not can_view(db, parent, user) or not photo or not photo['after_photo']:
                h.error_json(404, 'Photo not found.')
            else:
                send_bytes(h, photo['after_photo'], photo['after_mime'])
            return
        media = re.fullmatch(r'/api/red-tags/(\d+)/media/(\d+)', path)
        if media:
            parent = db.execute('SELECT * FROM redtag_findings WHERE id=?', (int(media[1]),)).fetchone()
            if not parent or not can_view(db, parent, user):
                h.error_json(404, 'Attachment not found.')
            else:
                send_media(h, db, parent['id'], int(media[2]))
            return
        match = re.fullmatch(r'/api/red-tags/(\d+)(/photo)?', path)
        if match:
            row = db.execute('SELECT * FROM redtag_findings WHERE id=?', (int(match[1]),)).fetchone()
            if not row or not can_view(db, row, user):
                h.error_json(404, 'Finding not found.')
            elif match[2]:
                send_bytes(h, row['photo'], row['photo_mime'])
            else:
                source = imported(db, [row['id']]).get(row['id'])
                before, updates = updates_with_media(db, row['id'], '/api/red-tags/' + str(row['id']), 'id,finding_id,actor,status,note,created_at')
                h.send_json(200, dict(finding=dict(finding(row), imported=bool(source), source=source, media=before), updates=updates))
            return
        if path == '/api/red-tags/monthly':
            month = parse_qs(urlsplit(h.path).query).get('month', [datetime.now(TZ).strftime('%Y-%m')])[0]
            h.send_json(200, monthly(db, month))
            return
        if path not in ('/api/red-tags', '/api/red-tags/print', '/api/red-tags/export'):
            h.error_json(404, 'Not found.')
            return
        if pic_only(user):
            # Whatever the query, a PIC account gets its own sections only (access.py allows it no print or export).
            history = parse_qs(urlsplit(h.path).query).get('view') == ['history']
            h.send_json(200, dict(findings=pic_rows(db, user, history)))
            return
        query = parse_qs(urlsplit(h.path).query)
        day = date_key(query.get('date', [datetime.now(TZ).date().isoformat()])[0])
        if query.get('inbox') == ['1'] and path == '/api/red-tags':
            rows = db.execute("SELECT * FROM redtag_findings WHERE assigned_user_id=? ORDER BY CASE WHEN status IN ('Resolved','Closed') THEN 1 ELSE 0 END, finding_date DESC,id DESC LIMIT 500", (user['id'],)).fetchall()
        elif path == '/api/red-tags/print' and 'ids' in query:
            # The tags ticked in the Print tab, in the order they were listed.
            ids = list(dict.fromkeys(query['ids'][0].split(',')))
            if not 1 <= len(ids) <= 300 or any(not re.fullmatch(r'\d{1,12}', i) for i in ids):
                raise ValueError('Choose up to 300 red tags to print.')
            found = {r['id']: r for r in db.execute('SELECT * FROM redtag_findings WHERE id IN (' + ','.join('?' * len(ids)) + ')', [int(i) for i in ids])}
            rows = [found[int(i)] for i in ids if int(i) in found]
            day = 'selected tags'
        elif path == '/api/red-tags' and query.get('view') == ['unprinted']:
            # The Print tab queue: open or in-progress tags never printed, oldest first.
            rows = db.execute("SELECT * FROM redtag_findings WHERE printed_at IS NULL AND status NOT IN ('Resolved','Closed') ORDER BY finding_date,id LIMIT 300").fetchall()
        elif path == '/api/red-tags' and 'q' in query:
            term = query['q'][0].strip()
            if not 2 <= len(term) <= 40:
                raise ValueError('Type at least 2 characters of the red tag ID.')
            pattern = '%' + term.replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%'
            rows = db.execute("SELECT * FROM redtag_findings WHERE red_tag_id LIKE ? ESCAPE '!' ORDER BY finding_date DESC,id DESC LIMIT 30", (pattern,)).fetchall()
        elif path == '/api/red-tags/print' and 'id' in query:
            # One tag, from its detail panel.
            if not re.fullmatch(r'\d{1,12}', query['id'][0]): raise ValueError('Choose a valid red tag.')
            rows = db.execute('SELECT * FROM redtag_findings WHERE id=?', (int(query['id'][0]),)).fetchall()
            if rows: day = rows[0]['finding_date']
        elif path == '/api/red-tags' and 'start' in query:
            # Calendar month: findings dated start..end inclusive, at most 45 days.
            start, end = date_key(query['start'][0]), date_key(query.get('end', [''])[0])
            if not 0 <= (date.fromisoformat(end) - date.fromisoformat(start)).days <= 45:
                raise ValueError('Choose a date range of up to 45 days.')
            rows = db.execute('SELECT * FROM redtag_findings WHERE finding_date BETWEEN ? AND ? ORDER BY finding_date,id LIMIT 1000', (start, end)).fetchall()
        elif path in ('/api/red-tags', '/api/red-tags/export') and query.get('view') == ['history']:
            # History is the closed red tags (Resolved or Closed), newest first; open ones live in Findings.
            rows = db.execute("SELECT * FROM redtag_findings WHERE status IN ('Resolved','Closed') ORDER BY finding_date DESC,id DESC LIMIT ?",
                              (5000 if path.endswith('/export') else 500,)).fetchall()
        elif path == '/api/red-tags' and query.get('view') == ['active']:
            rows = db.execute("SELECT * FROM redtag_findings WHERE status NOT IN ('Resolved','Closed') ORDER BY finding_date DESC,id DESC LIMIT 500").fetchall()
        else:
            rows = db.execute('SELECT * FROM redtag_findings WHERE finding_date=? ORDER BY id', (day,)).fetchall()
        rows = [row for row in rows if can_view(db, row, user)]
        if path.endswith('/print'):
            import redtag_public
            page = print_html(rows, day, lambda finding_id: redtag_public.link(db, finding_id), embedded=query.get('embed') == ['1'])
            send_bytes(h, page.encode(), 'text/html; charset=utf-8', frameable=True)
        elif path.endswith('/export'):
            output = io.StringIO(newline='')
            writer = csv.writer(output)
            writer.writerow(['Record Key', 'Red Tag ID', 'Date Open', 'Section', 'Machine / Equip',
                             'Hazard Identified', 'Before Picture', 'Type of Stop', 'Rank',
                             'Recommendation', 'PIC', 'Status', 'Issue By', 'Printed?', 'Printed Date', 'Printed By'])
            for r in rows:
                values = [str(r['id']), r['red_tag_id'], r['finding_date'], r['section'], r['machine'],
                          r['hazard'], '', r['type_of_stop'], r['rank'], r['recommendation'], r['pic'],
                          r['status'], r['issued_by'], bool(r['printed_at']),
                          datetime.fromtimestamp(r['printed_at'], TZ).isoformat() if r['printed_at'] else '', r['printed_by'] or '']
                # Prevent uploaded/user-entered text from becoming spreadsheet formulas.
                writer.writerow(["'" + str(v) if str(v).lstrip().startswith(('=', '+', '-', '@')) else v for v in values])
            send_bytes(h, ('\ufeff' + output.getvalue()).encode('utf-8'), 'text/csv; charset=utf-8',
                       'red-tags-history.csv' if query.get('view') == ['history'] else 'genba-' + day + '.csv')
        else:
            h.send_json(200, dict(date=day, findings=listed(db, rows)))
    except ValueError as error:
        h.error_json(400, str(error))

def change(h, db, path, method, data, user):
    try:
        match = re.fullmatch(r'/api/red-tags/(\d+)', path)
        if method == 'DELETE' and match:
            if user['role'] not in ('admin', 'executive'):
                h.error_json(403, 'Only Executives and Administrators can delete red tags.')
                return
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM redtag_findings WHERE id=?', (int(match[1]),)).fetchone()
            if not row:
                h.error_json(404, 'Finding not found.')
                return
            if type(data.get('revision')) is not int or data['revision'] != row['revision']:
                h.error_json(409, 'This finding changed. Reload it before deleting.')
                return
            db.execute('INSERT INTO redtag_deletions(finding_id,red_tag_id,request_key,deleted_by,deleted_at) VALUES(?,?,?,?,?)',
                       (row['id'], row['red_tag_id'], row['request_key'], user['id'], int(time.time())))
            db.execute('DELETE FROM redtag_media WHERE finding_id=?', (row['id'],))
            db.execute('DELETE FROM redtag_updates WHERE finding_id=?', (row['id'],))
            db.execute('DELETE FROM redtag_findings WHERE id=?', (row['id'],))
            db.commit()
            h.send_json(200, dict(ok=True))
            return
        if path == '/api/red-tags/settings' and method == 'PATCH':
            if user['role'] not in ('admin', 'executive'):
                h.error_json(403, 'Executive or Admin access required.')
                return
            sections = data.get('sections')
            if not isinstance(sections, list) or not 1 <= len(sections) <= 100:
                raise ValueError('Keep between 1 and 100 sections.')
            clean, names = [], set()
            for section in sections:
                if not isinstance(section, dict): raise ValueError('Invalid section.')
                name, pics = section.get('name'), section.get('pics')
                if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100 or name.strip().casefold() in names:
                    raise ValueError('Sections need unique names of up to 100 characters.')
                if not isinstance(pics, list) or not 1 <= len(pics) <= 30 or any(not isinstance(p, str) or not 1 <= len(p.strip()) <= 80 for p in pics):
                    raise ValueError('Each section needs 1–30 PIC names of up to 80 characters.')
                if len({p.strip().casefold() for p in pics}) != len(pics): raise ValueError('Remove duplicate PIC names.')
                names.add(name.strip().casefold())
                clean.append(dict(name=name.strip(), pics=[p.strip() for p in pics]))
            if type(data.get('revision')) is not int: raise ValueError('Provide the section list revision.')
            current = settings(db)
            stops = choice_list(data['stops'], 'Type of stop', 30) if 'stops' in data else current['stops']
            ranks = choice_list(data['ranks'], 'Rank', 12, with_note=True) if 'ranks' in data else current['ranks']
            assignments = data.get('assignments', [])
            valid_pairs = {(s['name'], p) for s in clean for p in s['pics']}
            seen = set()
            if not isinstance(assignments, list) or len(assignments) > 3000: raise ValueError('Invalid PIC account assignments.')
            for assignment in assignments:
                if not isinstance(assignment, dict): raise ValueError('Invalid PIC account assignment.')
                pair = (assignment.get('section'), assignment.get('pic'))
                account_id = assignment.get('user_id')
                if not all(isinstance(x, str) for x in pair) or pair not in valid_pairs or pair in seen or type(account_id) is not int:
                    raise ValueError('Assign each listed PIC to at most one account.')
                account = db.execute('SELECT * FROM users WHERE id=? AND active=1', (account_id,)).fetchone()
                if not account or not set(access.features(account)) & {'red-tag', 'red-tag-pic'}:
                    raise ValueError('Assigned accounts need Red Tag or PIC action access and must be active.')
                seen.add(pair)
            cursor = db.execute('UPDATE redtag_settings SET sections_json=?,stops_json=?,ranks_json=?,revision=revision+1 WHERE id=1 AND revision=?',
                                (json.dumps(clean), json.dumps(stops), json.dumps(ranks), data['revision']))
            if cursor.rowcount != 1:
                h.error_json(409, 'Someone else changed the red tag lists. Reload before saving.')
                return
            db.execute('DELETE FROM redtag_pic_accounts')
            for assignment in assignments:
                db.execute('INSERT INTO redtag_pic_accounts(section,pic,user_id) VALUES(?,?,?)',
                           (assignment['section'], assignment['pic'], assignment['user_id']))
            for section, pic in valid_pairs:
                account_id = next((a['user_id'] for a in assignments if (a['section'], a['pic']) == (section, pic)), None)
                db.execute("UPDATE redtag_findings SET assigned_user_id=?,revision=revision+1 WHERE section=? AND pic=? AND status NOT IN ('Resolved','Closed') AND assigned_user_id IS NOT ?",
                           (account_id, section, pic, account_id))
            db.commit()
            h.send_json(200, settings(db, user))
            return
        if path == '/api/red-tags' and method == 'POST':
            if 'red-tag' not in access.features(user):
                h.error_json(403, 'Genba finding access is required to create findings.')
                return
            create(h, db, data, user)
            return
        if path == '/api/red-tags/printed' and method == 'POST':
            ids = data.get('ids')
            if not isinstance(ids, list) or not 1 <= len(ids) <= 1000 or any(type(x) is not int or x < 1 for x in ids):
                raise ValueError('Select valid findings to confirm printed.')
            for key in set(ids):
                row = db.execute('SELECT * FROM redtag_findings WHERE id=?', (key,)).fetchone()
                if not row or not can_view(db, row, user):
                    h.error_json(404, 'Finding not found.')
                    return
            for key in set(ids):
                db.execute('UPDATE redtag_findings SET printed_at=?,printed_by=? WHERE id=?', (int(time.time()), user['display_name'], key))
            db.commit()
            h.send_json(200, dict(ok=True))
            return
        returned = re.fullmatch(r'/api/red-tags/(\d+)/return', path)
        if method == 'POST' and returned:
            if user['role'] not in ('admin', 'executive'):
                h.error_json(403, 'Only Executives and Administrators can return red tags.')
                return
            return_tag(h, db, int(returned[1]), data, user)
            return
        details = re.fullmatch(r'/api/red-tags/(\d+)/details', path)
        if method == 'PATCH' and details:
            if user['role'] not in ('admin', 'executive'):
                h.error_json(403, 'Only Executives and Administrators can edit red tag details.')
                return
            edit_details(h, db, int(details[1]), data, user)
            return
        match = re.fullmatch(r'/api/red-tags/(\d+)', path)
        if method == 'PATCH' and match:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM redtag_findings WHERE id=?', (int(match[1]),)).fetchone()
            if not row or not can_view(db, row, user):
                h.error_json(404, 'Finding not found.')
                return
            if pic_only(user) and row['status'] in ('Resolved', 'Closed'):
                h.error_json(409, 'This red tag is already closed.')
                return
            # Anyone who can see a red tag can post an update on it, whoever raised it or is assigned to it.
            status, note = data.get('status'), data.get('note', '')
            if status not in STATUSES or not isinstance(note, str) or not 1 <= len(note.strip()) <= 2000:
                raise ValueError('Choose a valid status and add an action note of up to 2,000 characters.')
            if pic_only(user) and status not in ('In progress', 'Closed'):
                raise ValueError('Save progress or close the red tag.')
            # The PIC closes a tag by sending the after photo; only Executives/Admins can resolve or close without one.
            photos, video = evidence(data, 'after_photos', 'after_video', 'after_photo')
            pic_closing = status == 'Closed' and bool(photos)
            if status in ('Resolved', 'Closed') and user['role'] not in ('admin', 'executive') and not pic_closing:
                h.error_json(403, 'Add an after photo to close this red tag.')
                return
            if type(data.get('revision')) is not int or data['revision'] != row['revision']:
                h.error_json(409, 'This finding changed. Reopen it before updating.')
                return
            raw, mime = photos[0] if photos else (None, None)
            if status == 'Action taken · awaiting review' and not raw:
                raise ValueError('Upload an after picture when submitting an action for review.')
            db.execute('UPDATE redtag_findings SET status=?,return_note=NULL,revision=revision+1 WHERE id=?', (status, row['id']))
            cursor = db.execute('INSERT INTO redtag_updates(finding_id,actor,status,note,created_at,after_photo,after_mime) VALUES(?,?,?,?,?,?,?)',
                       (row['id'], user['display_name'], status, note.strip(), int(time.time()), raw, mime))
            save_media(db, row['id'], cursor.lastrowid, 'after', photos[1:], video)
            db.commit()
            h.send_json(200, dict(ok=True))
            return
        h.error_json(404, 'Not found.')
    except (ValueError, TypeError, binascii.Error) as error:
        h.error_json(400, str(error))

def return_tag(h, db, finding_id, data, user):
    """SHE sends an update back: the tag is Open again, with the reason shown to the PIC until their next update.
    The rejected update and its photos stay in the history."""
    reason = data.get('reason')
    if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 1000:
        raise ValueError('Say what needs to be corrected (up to 1,000 characters).')
    db.execute('BEGIN IMMEDIATE')
    row = db.execute('SELECT * FROM redtag_findings WHERE id=?', (finding_id,)).fetchone()
    if not row:
        h.error_json(404, 'Finding not found.')
        return
    if type(data.get('revision')) is not int or data['revision'] != row['revision']:
        h.error_json(409, 'This red tag changed. Reopen it before returning it.')
        return
    if row['status'] == 'Open':
        raise ValueError('This red tag is already open.')
    # A closed tag may have missed later changes to who the PIC name belongs to.
    linked = db.execute('SELECT user_id FROM redtag_pic_accounts WHERE section=? AND pic=?', (row['section'], row['pic'])).fetchone()
    db.execute("UPDATE redtag_findings SET status='Open',return_note=?,assigned_user_id=?,revision=revision+1 WHERE id=?",
               (reason.strip(), linked['user_id'] if linked else row['assigned_user_id'], finding_id))
    db.execute("INSERT INTO redtag_updates(finding_id,actor,status,note,created_at) VALUES(?,?,'Open',?,?)",
               (finding_id, user['display_name'], 'Returned: ' + reason.strip(), int(time.time())))
    db.commit()
    h.send_json(200, dict(ok=True))


EDITABLE = [('finding_date', 'date', 10), ('section', 'section', 100), ('pic', 'PIC', 80), ('machine', 'machine / equipment', 200),
            ('type_of_stop', 'type of stop', 100), ('rank', 'rank', 100), ('hazard', 'hazard', 4000), ('recommendation', 'recommendation', 4000)]


def edit_details(h, db, finding_id, data, user):
    """Executives correct a red tag's details. The tag ID, photo and status stay; the change is logged in its history."""
    db.execute('BEGIN IMMEDIATE')
    row = db.execute('SELECT * FROM redtag_findings WHERE id=?', (finding_id,)).fetchone()
    if not row:
        h.error_json(404, 'Finding not found.')
        return
    if type(data.get('revision')) is not int or data['revision'] != row['revision']:
        h.error_json(409, 'This red tag changed. Reopen it before editing.')
        return
    clean = {}
    for key, label, maximum in EDITABLE:
        value = data.get(key)
        if key == 'finding_date':
            clean[key] = date_key(value)
            continue
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= maximum:
            raise ValueError('Fill in ' + label + ' (up to ' + format(maximum, ',') + ' characters).')
        clean[key] = value.strip()
    moved = (clean['section'], clean['pic']) != (row['section'], row['pic'])
    if moved and not any(s['name'] == clean['section'] and clean['pic'] in s['pics'] for s in settings(db)['sections']):
        raise ValueError('Select a current section and one of its PICs.')
    changed = [(key, label) for key, label, _ in EDITABLE if clean[key] != row[key]]
    if not changed:
        raise ValueError('Nothing changed.')
    assignee = row['assigned_user_id']
    if moved and row['status'] not in ('Resolved', 'Closed'):
        linked = db.execute('SELECT user_id FROM redtag_pic_accounts WHERE section=? AND pic=?', (clean['section'], clean['pic'])).fetchone()
        assignee = linked['user_id'] if linked else None
    db.execute('UPDATE redtag_findings SET ' + ','.join(k + '=?' for k in clean) + ',assigned_user_id=?,revision=revision+1 WHERE id=?',
               (*clean.values(), assignee, finding_id))
    short = lambda v: v if len(v) <= 60 else v[:57] + '...'
    parts = [label[0].upper() + label[1:] + (' updated' if key in ('hazard', 'recommendation') else ': ' + short(row[key]) + ' to ' + short(clean[key]))
             for key, label in changed]
    db.execute('INSERT INTO redtag_updates(finding_id,actor,status,note,created_at) VALUES(?,?,?,?,?)',
               (finding_id, user['display_name'], row['status'], 'Details edited. ' + '. '.join(parts) + '.', int(time.time())))
    db.commit()
    h.send_json(200, dict(finding=finding(db.execute('SELECT * FROM redtag_findings WHERE id=?', (finding_id,)).fetchone())))


def create(h, db, data, user):
    request_key = data.get('request_key')
    if not isinstance(request_key, str) or not re.fullmatch(r'[a-zA-Z0-9-]{16,80}', request_key):
        raise ValueError('Provide a submission reference.')
    signature = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    db.execute('BEGIN IMMEDIATE')
    previous = db.execute('SELECT * FROM redtag_findings WHERE request_key=?', (request_key,)).fetchone()
    if previous:
        if previous['user_id'] != user['id'] or previous['request_json'] != signature:
            h.error_json(409, 'Submission reference already used. Start a new finding.')
        else:
            h.send_json(200, dict(finding=finding(previous)))
        return
    if db.execute('SELECT 1 FROM redtag_deletions WHERE request_key=?', (request_key,)).fetchone():
        h.error_json(409, 'This finding was deleted. Start a new finding.')
        return
    day = date_key(data.get('finding_date'))
    clean = {}
    for key, maximum in [('section', 100), ('pic', 80), ('machine', 200), ('hazard', 4000),
                         ('type_of_stop', 100), ('rank', 100), ('recommendation', 4000)]:
        value = data.get(key)
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= maximum:
            raise ValueError('Fill in ' + key.replace('_', ' ') + ' (up to ' + str(maximum) + ' characters).')
        clean[key] = value.strip()
    config = settings(db)
    if data.get('settings_revision') != config['revision']:
        h.error_json(409, 'The section/PIC list changed. Reload the form before submitting.')
        return
    if not any(s['name'] == clean['section'] and clean['pic'] in s['pics'] for s in config['sections']):
        raise ValueError('Select a current section and its PIC.')
    status = data.get('status', 'Open')
    if status not in STATUSES: raise ValueError('Choose a valid status.')
    if status in ('Resolved', 'Closed') and user['role'] not in ('admin', 'executive'):
        h.error_json(403, 'Executive verification is required for resolved or closed findings.')
        return
    photos, video = evidence(data, 'photos', 'video', 'photo')
    if not photos:
        raise ValueError('Add a picture (JPEG, PNG or WebP, up to 2 MB).')
    raw, mime = photos[0]
    # The unique ID is allocated inside the same transaction as the finding.
    period = day[2:7].replace('-', '')
    prefix = 'RT' + period + '-'
    existing = db.execute('SELECT red_tag_id FROM redtag_findings WHERE red_tag_id LIKE ? UNION SELECT red_tag_id FROM redtag_deletions WHERE red_tag_id LIKE ?', (prefix + '%', prefix + '%')).fetchall()
    number = max([int(r[0].split('-')[-1]) for r in existing] or [0]) + 1
    tag = prefix + str(number).zfill(3)
    cursor = db.execute('''INSERT INTO redtag_findings(red_tag_id,user_id,finding_date,section,pic,machine,hazard,
        type_of_stop,rank,recommendation,status,issued_by,photo,photo_mime,request_key,request_json,created_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
        (tag, user['id'], day, clean['section'], clean['pic'], clean['machine'], clean['hazard'],
         clean['type_of_stop'], clean['rank'], clean['recommendation'], status, user['display_name'], raw, mime,
         request_key, signature, int(time.time())))
    assigned = db.execute('SELECT user_id FROM redtag_pic_accounts WHERE section=? AND pic=?', (clean['section'], clean['pic'])).fetchone()
    db.execute('UPDATE redtag_findings SET assigned_user_id=? WHERE id=?', (assigned['user_id'] if assigned else None, cursor.lastrowid))
    save_media(db, cursor.lastrowid, None, 'before', photos[1:], video)
    db.commit()
    h.send_json(201, dict(finding=finding(db.execute('SELECT * FROM redtag_findings WHERE id=?', (cursor.lastrowid,)).fetchone())))

def finding_link(finding_id):
    base = os.environ.get('SHE_PUBLIC_URL', 'https://she.sugidigital.org').strip().rstrip('/')
    parsed = urlsplit(base)
    if (parsed.scheme not in ('http', 'https') or not parsed.netloc or parsed.username or
            parsed.password or parsed.query or parsed.fragment or len(base) > 512):
        raise ValueError('Set SHE_PUBLIC_URL to the public SHE Digital address before printing.')
    return base + '/#/red-tag/' + str(int(finding_id))


def qr_svg(url):
    qr = QrCode.encode_text(url, QrCode.Ecc.MEDIUM)
    # Four blank modules on every side keep the code readable on printed cards.
    border = 4
    size = qr.get_size() + border * 2
    path = ''.join(f'M{x+border},{y+border}h1v1h-1z' for y in range(qr.get_size())
                   for x in range(qr.get_size()) if qr.get_module(x, y))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
            'shape-rendering="crispEdges" role="img" aria-label="QR code to open this red tag">'
            f'<rect width="{size}" height="{size}" fill="#fff"/><path d="{path}" fill="#000"/></svg>')


def print_html(rows, day, link=None, embedded=False):
    link = link or finding_link
    esc = lambda value: html.escape(str(value))
    cards = []
    for r in rows:
        url = link(r['id'])
        fields = [('Area', r['section']), ('Equip', r['machine']), ('PIC', r['pic']),
                  ('Date', date.fromisoformat(r['finding_date']).strftime('%d/%m/%y')),
                  ('Status', r['status']), ('Type of stop', r['type_of_stop']), ('Rank', r['rank']),
                  ('Issue by', r['issued_by']), ('Physical RT', '________')]
        cards.append('<article class="genba-card"><header class="genba-print-header"><h2>RED TAG ATTACHMENT</h2><strong>' + esc(r['red_tag_id']) + '</strong></header>'
                     '<div class="genba-print-media"><img class="genba-photo" src="/api/red-tags/' + str(r['id']) + '/photo" alt="Before picture">'
                     '<div class="genba-print-side"><a class="genba-qr" href="' + esc(url) + '" aria-label="Open ' + esc(r['red_tag_id']) + '">' + qr_svg(url) + '</a>'
                     '<dl>' + ''.join('<div><dt>' + label + ':</dt><dd>' + esc(value) + '</dd></div>' for label, value in fields) + '</dl></div></div>'
                     '<div class="genba-print-notes"><p><strong>Issue:</strong> ' + esc(r['hazard']) + '</p><p><strong>Action:</strong> ' + esc(r['recommendation']) + '</p></div>'
                     '<footer class="genba-print-footer"><span>Staple to physical red tag</span><span>' + esc(r['red_tag_id']) + '</span></footer></article>')
    sheets = ['<section class="genba-print-sheet">' + ''.join(cards[start:start+6]) + '</section>'
              for start in range(0, len(cards), 6)]
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>Safety genba · ' + esc(day) + '</title><link rel="stylesheet" href="/redtag.css?v=20261204-popup1"></head><body class="genba-print' + (' is-embedded' if embedded else '') + '" data-tag-ids="' + ','.join(str(r['id']) for r in rows) + '">'
            '<div class="genba-print-toolbar"><div class="genba-print-toolbar-heading"><h1>Safety genba findings · ' + esc(day) + '</h1>'
            '<button id="genbaPrintButton" type="button"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M6 8V3h12v5M6 17H3V9h18v8h-3M6 14h12v7H6z"/><path d="M17 11h1"/></svg>Print / Save PDF</button></div><p>' + str(len(rows)) +
            ' finding(s). Print on A4 at 100% / actual size, with browser headers and footers turned off.</p></div>' +
            ''.join(sheets) + ('<p>No findings for this date.</p>' if not rows else '') + '<script src="/redtag-print.js?v=20261204-popup1"></script></body></html>')


def decode_photo(photo):
    if not isinstance(photo, str): raise ValueError('Add a picture (JPEG, PNG or WebP, up to 2 MB).')
    match = re.fullmatch(r'data:(image/(?:jpeg|png|webp));base64,([A-Za-z0-9+/=]+)', photo)
    if not match: raise ValueError('Use a JPEG, PNG or WebP picture.')
    raw = base64.b64decode(match[2], validate=True)
    if not 1 <= len(raw) <= 2_000_000: raise ValueError('Picture must be at most 2 MB.')
    mime = match[1]
    valid = (mime == 'image/jpeg' and raw.startswith(b'\xff\xd8\xff') or
             mime == 'image/png' and raw.startswith(b'\x89PNG\r\n\x1a\n') or
             mime == 'image/webp' and raw[:4] == b'RIFF' and raw[8:12] == b'WEBP')
    if not valid: raise ValueError('The picture content does not match its file type.')
    return raw, mime


MAX_PHOTOS = 5
VIDEO_BYTES = 25_000_000


def decode_video(video):
    match = re.fullmatch(r'data:(video/(?:mp4|quicktime|webm));base64,([A-Za-z0-9+/=]+)', video) if isinstance(video, str) else None
    if not match: raise ValueError('Use an MP4, MOV or WebM video.')
    raw = base64.b64decode(match[2], validate=True)
    if not 1 <= len(raw) <= VIDEO_BYTES: raise ValueError('The video must be at most 25 MB (about 30 seconds).')
    mime = match[1]
    valid = raw[4:8] == b'ftyp' if mime in ('video/mp4', 'video/quicktime') else raw[:4] == b'\x1a\x45\xdf\xa3'
    if not valid: raise ValueError('The video content does not match its file type.')
    return raw, mime


def evidence(data, photos_key, video_key, single_key):
    """Photos (up to 5, first is the cover) and an optional video from a request. One photo under the
    older single-photo key is still accepted."""
    photos = data.get(photos_key)
    if photos is None:
        photos = [data[single_key]] if data.get(single_key) else []
    if not isinstance(photos, list) or len(photos) > MAX_PHOTOS:
        raise ValueError('Add up to 5 pictures.')
    decoded = [decode_photo(photo) for photo in photos]
    video = decode_video(data[video_key]) if data.get(video_key) else None
    return decoded, video


def save_media(db, finding_id, update_id, stage, photos, video):
    now = int(time.time())
    items = [('photo', raw, mime) for raw, mime in photos] + ([('video', video[0], video[1])] if video else [])
    for position, (kind, raw, mime) in enumerate(items, start=1):
        db.execute('INSERT INTO redtag_media(finding_id,update_id,stage,kind,mime,data,position,created_at) VALUES(?,?,?,?,?,?,?,?)',
                   (finding_id, update_id, stage, kind, mime, raw, position, now))


def media_items(db, finding_id, base):
    """Evidence for a finding: its before items (cover first) and, per update, its after items."""
    rows = db.execute('SELECT id,update_id,stage,kind,mime FROM redtag_media WHERE finding_id=? ORDER BY update_id IS NOT NULL,update_id,position', (finding_id,)).fetchall()
    before = [dict(kind='photo', url=base + '/photo')] + [dict(kind=r['kind'], mime=r['mime'], url=base + '/media/' + str(r['id'])) for r in rows if r['update_id'] is None]
    after = {}
    for r in rows:
        if r['update_id'] is not None:
            after.setdefault(r['update_id'], []).append(dict(kind=r['kind'], mime=r['mime'], url=base + '/media/' + str(r['id'])))
    return before, after


def updates_with_media(db, finding_id, base, columns):
    before, after = media_items(db, finding_id, base)
    updates = []
    for row in db.execute('SELECT ' + columns + ',(after_photo IS NOT NULL) AS has_after_photo FROM redtag_updates WHERE finding_id=? ORDER BY id', (finding_id,)):
        update = dict(row)
        first = [dict(kind='photo', url=base + '/updates/' + str(row['id']) + '/photo')] if row['has_after_photo'] else []
        update['media'] = first + after.get(row['id'], [])
        updates.append(update)
    return before, updates


def send_media(h, db, finding_id, media_id):
    row = db.execute('SELECT kind,mime,data FROM redtag_media WHERE id=? AND finding_id=?', (media_id, finding_id)).fetchone()
    if not row:
        h.error_json(404, 'Attachment not found.')
    else:
        send_bytes(h, row['data'], row['mime'], ranges=row['kind'] == 'video')
