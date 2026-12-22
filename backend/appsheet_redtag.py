"""Import and keep in sync the Red Tag records collected in the old AppSheet app.

AppSheet's Main table is read from a published-to-web CSV link (SHE_APPSHEET_CSV_URL).
Photos are read from a copy of the AppSheet Main_Images folder (SHE_APPSHEET_PHOTOS_DIR).

The import is idempotent: each AppSheet row is linked to one SHE finding by its Record Key
(or its Red Tag ID for old rows without one). Re-running creates nothing new for rows already
imported; a row that changed in AppSheet updates its SHE finding ("AppSheet change wins").
Rows whose Red Tag ID is already used by a SHE-created finding are reported and skipped.
A finding deleted in SHE stays deleted.

Run by hand:  python backend/appsheet_redtag.py [--dry-run] [--csv FILE_OR_URL] [--photos DIR]
"""
import csv
import hashlib
import io
import json
import logging
import os
import re
import struct
import sys
import time
import zlib
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.request import Request, urlopen

import redtag

LOG = logging.getLogger('she.appsheet')
CSV_URL_ENV = 'SHE_APPSHEET_CSV_URL'
PHOTOS_ENV = 'SHE_APPSHEET_PHOTOS_DIR'
DEFAULT_PHOTOS_DIR = '/data/appsheet/Main_Images'
NOT_RECORDED = 'Not recorded'
ISSUER = 'AppSheet'
REQUIRED_COLUMNS = ('Red Tag ID', 'Date Open', 'Section', 'Status')

# Agreed with the SHE team: merge AppSheet's variant section names into SHE's list.
SECTION_ALIASES = {
    'floor carpet 1&2': 'Floor Carpet', 'floor carpet 3&4': 'Floor Carpet',
    'roll making 1': 'Roll Making', 'roll making 2': 'Roll Making',
    'raw mat store': 'Raw Material Store',
}
PIC_ALIASES = {'yusop': 'Yusof'}
STATUS_MAP = {'close': 'Closed', 'closed': 'Closed', 'open': 'Open', 'in progress': 'In progress',
              'resolved': 'Resolved'}
LIMITS = dict(section=100, pic=80, machine=200, hazard=4000, type_of_stop=100, rank=100, recommendation=4000)


def init(db):
    # No foreign key: the link must outlive a finding deleted in SHE, so it is not re-imported.
    db.execute('''CREATE TABLE IF NOT EXISTS redtag_appsheet_links (
        source_key TEXT PRIMARY KEY, record_key TEXT NOT NULL, red_tag_id TEXT NOT NULL,
        finding_id INTEGER NOT NULL, row_hash TEXT NOT NULL, after_file TEXT NOT NULL DEFAULT '',
        synced_at INTEGER NOT NULL)''')
    if 'source_status' not in {r['name'] for r in db.execute('PRAGMA table_info(redtag_appsheet_links)')}:
        # The row's own status at the last sync, so an unrelated AppSheet edit does not undo an update made in SHE.
        db.execute('ALTER TABLE redtag_appsheet_links ADD COLUMN source_status TEXT')
    db.execute('CREATE INDEX IF NOT EXISTS redtag_appsheet_tag ON redtag_appsheet_links(red_tag_id)')


# ---------------------------------------------------------------- mapping

def parse_date(value):
    """AppSheet exports M/D/YYYY; also accept ISO dates. Returns YYYY-MM-DD or ''."""
    value = (value or '').strip()
    if not value:
        return ''
    match = re.fullmatch(r'(\d{1,2})/(\d{1,2})/(\d{4})', value)
    if match:
        return date(int(match[3]), int(match[1]), int(match[2])).isoformat()
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        return date.fromisoformat(value).isoformat()
    raise ValueError('Unrecognised date: ' + value)


def text(value, key):
    value = re.sub(r'\s+', ' ', (value or '').strip()) if key not in ('hazard', 'recommendation') else (value or '').strip()
    return (value or NOT_RECORDED)[:LIMITS[key]]


def map_section(value, sections):
    value = re.sub(r'\s+', ' ', (value or '').strip())
    if not value:
        return NOT_RECORDED
    value = SECTION_ALIASES.get(value.casefold(), value)
    return next((s['name'] for s in sections if s['name'].casefold() == value.casefold()), value)[:100]


def map_pic(value, section, sections):
    """Returns (stored PIC text, PIC name used to find the assigned account)."""
    parts = [p.strip() for p in re.split(r'/', (value or '').strip()) if p.strip()]
    if not parts:
        return NOT_RECORDED, None
    known = [p for s in sections for p in s['pics'] if s['name'] == section] + [p for s in sections for p in s['pics']]
    names = []
    for part in parts:
        part = PIC_ALIASES.get(part.casefold(), part)
        names.append(next((p for p in known if p.casefold() == part.casefold()), part[:1].upper() + part[1:]))
    return '/'.join(names)[:80], names[0]


def map_stop(value):
    value = (value or '').strip()
    match = re.fullmatch(r'(?:stop\s*)?([1-6])', value, re.I)
    if match:
        return 'STOP ' + match[1]
    if re.fullmatch(r'5\s*s', value, re.I):
        return '5S'
    return text(value, 'type_of_stop')


def map_rank(value):
    value = (value or '').strip()
    if value.upper() in ('A', 'B', 'C'):
        return value.upper()
    if re.fullmatch(r'5\s*s', value, re.I):
        return '5S'
    return text(value, 'rank')


def map_status(row):
    value = (row.get('Status') or '').strip().casefold()
    if value in STATUS_MAP:
        return STATUS_MAP[value]
    if value:
        return 'Open'
    # Blank status: AppSheet closed rows always carry a close date or after picture.
    return 'Closed' if (row.get('Date Close') or '').strip() or (row.get('After Picture') or '').strip() else 'Open'


def source_key(row):
    record_key = (row.get('Record Key') or '').strip()
    return record_key if record_key else 'id:' + row['Red Tag ID'].strip()


def map_row(row, sections):
    """Map one AppSheet Main row to SHE finding fields. Returns None for an empty shell row."""
    tag = (row.get('Red Tag ID') or '').strip()
    day = parse_date(row.get('Date Open'))
    if not tag or not day:
        return None
    if not re.fullmatch(r'RT\d{4}-\d{3,}', tag):
        raise ValueError('Unrecognised Red Tag ID: ' + tag)
    section = map_section(row.get('Section'), sections)
    pic, assignee = map_pic(row.get('PIC'), section, sections)
    closed = parse_date(row.get('Date Close'))
    printed = (row.get('Printed?') or '').strip().upper() == 'TRUE'
    return dict(
        source_key=source_key(row), record_key=(row.get('Record Key') or '').strip(), red_tag_id=tag,
        finding_date=day, section=section, pic=pic, assignee=assignee,
        machine=text(row.get('Machine / Equipment'), 'machine'), hazard=text(row.get('Hazard Identified'), 'hazard'),
        type_of_stop=map_stop(row.get('Type of Stop')), rank=map_rank(row.get('Rank')),
        recommendation=text(row.get('Recommendation'), 'recommendation'), status=map_status(row),
        remarks=(row.get('Remarks') or '').strip()[:2000], date_close=closed,
        before_file=Path((row.get('Before Picture') or '').strip()).name,
        after_file=Path((row.get('After Picture') or '').strip()).name,
        printed_date=(parse_date(row.get('Printed Date')) if printed else '') or (day if printed else ''))


# ---------------------------------------------------------------- photos

def placeholder_png(width=480, height=360):
    """Plain light-grey PNG used until the AppSheet photo file is available."""
    raw = b''.join(b'\x00' + b'\xe5\xe7\xeb' * width for _ in range(height))
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)) +
            chunk(b'IDAT', zlib.compress(raw, 9)) + chunk(b'IEND', b''))


PLACEHOLDER = placeholder_png()


def load_photo(photos_dir, name):
    """Returns (bytes, mime) for an AppSheet photo file, or None when it is not available."""
    if not name or not photos_dir or '/' in name or '\\' in name or name in ('.', '..'):
        return None
    path = Path(photos_dir) / name
    try:
        content = path.read_bytes()
    except OSError:
        return None
    if not 1 <= len(content) <= 2_000_000:
        LOG.warning('AppSheet photo %s is empty or over 2 MB; skipped.', name)
        return None
    if content.startswith(b'\xff\xd8\xff'):
        return content, 'image/jpeg'
    if content.startswith(b'\x89PNG\r\n\x1a\n'):
        return content, 'image/png'
    if content[:4] == b'RIFF' and content[8:12] == b'WEBP':
        return content, 'image/webp'
    LOG.warning('AppSheet photo %s is not a JPEG, PNG or WebP picture; skipped.', name)
    return None


# ---------------------------------------------------------------- reading the sheet

def read_rows(source):
    """Read the AppSheet Main table from a published CSV URL or a local CSV file."""
    if re.match(r'https?://', source):
        if not source.startswith('https://docs.google.com/'):
            raise ValueError('The AppSheet CSV link must be a published docs.google.com link.')
        with urlopen(Request(source, headers={'User-Agent': 'SHE-Digital-RedTag-Sync'}), timeout=60) as response:
            content = response.read(50_000_000).decode('utf-8-sig')
    else:
        content = Path(source).read_text(encoding='utf-8-sig')
    reader = csv.DictReader(io.StringIO(content, newline=''))
    missing = [c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise ValueError('The AppSheet CSV is missing columns: ' + ', '.join(missing) +
                         '. Publish the Main tab as CSV.')
    return list(reader)


# ---------------------------------------------------------------- import

def epoch(day, end_of_day=False):
    moment = datetime.fromisoformat(day + ('T17:00:00' if end_of_day else 'T08:00:00')).replace(tzinfo=redtag.TZ)
    return int(moment.timestamp())


def row_hash(mapped, before, after):
    data = {k: v for k, v in mapped.items() if k != 'assignee'}
    data.update(before_available=before is not None, after_available=after is not None)
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def assigned_user(db, section, assignee):
    if not assignee:
        return None
    found = db.execute('SELECT user_id FROM redtag_pic_accounts WHERE section=? AND pic=?', (section, assignee)).fetchone()
    return found['user_id'] if found else None


def import_user(db):
    user = db.execute("SELECT id FROM users WHERE role='admin' AND active=1 ORDER BY id LIMIT 1").fetchone()
    if not user:
        raise ValueError('Create the first SHE administrator before importing AppSheet records.')
    return user['id']


def add_closing_history(db, finding_id, mapped, after):
    if mapped['status'] not in ('Resolved', 'Closed') and not after and not mapped['remarks']:
        return
    note = mapped['remarks'] or ('Closed in AppSheet.' if mapped['status'] in ('Resolved', 'Closed') else 'Action recorded in AppSheet.')
    stamp = epoch(mapped['date_close'], True) if mapped['date_close'] else int(time.time())
    db.execute('INSERT INTO redtag_updates(finding_id,actor,status,note,created_at,after_photo,after_mime) VALUES(?,?,?,?,?,?,?)',
               (finding_id, ISSUER, mapped['status'], note, stamp, after[0] if after else None, after[1] if after else None))


def import_rows(db, rows, photos_dir=None, dry_run=False):
    """Create or update SHE findings for AppSheet rows. Caller owns the transaction."""
    init(db)
    sections = redtag.settings(db)['sections']
    report = dict(rows=len(rows), created=0, updated=0, unchanged=0, skipped_empty=0, deleted_in_she=0,
                  conflicts=[], errors=[], missing_photos=0)
    owner = None if dry_run else import_user(db)
    now = int(time.time())
    seen = set()
    for row in rows:
        try:
            mapped = map_row(row, sections)
        except (ValueError, KeyError) as error:
            report['errors'].append(f"{row.get('Red Tag ID', '?')}: {error}")
            continue
        if mapped is None:
            report['skipped_empty'] += 1
            continue
        if mapped['source_key'] in seen:
            report['errors'].append(mapped['red_tag_id'] + ': duplicate Record Key in AppSheet; second row skipped.')
            continue
        seen.add(mapped['source_key'])
        before = load_photo(photos_dir, mapped['before_file'])
        after = load_photo(photos_dir, mapped['after_file'])
        report['missing_photos'] += bool(mapped['before_file'] and not before) + bool(mapped['after_file'] and not after)
        digest = row_hash(mapped, before, after)
        link = (db.execute('SELECT * FROM redtag_appsheet_links WHERE source_key=?', (mapped['source_key'],)).fetchone() or
                db.execute('SELECT * FROM redtag_appsheet_links WHERE red_tag_id=? AND (record_key=? OR record_key=\'\')',
                           (mapped['red_tag_id'], mapped['record_key'])).fetchone())
        if link:
            current = db.execute('SELECT * FROM redtag_findings WHERE id=?', (link['finding_id'],)).fetchone()
            if not current:
                report['deleted_in_she'] += 1
                continue
            if link['row_hash'] == digest and link['source_key'] == mapped['source_key']:
                report['unchanged'] += 1
                if link['source_status'] is None and not dry_run:
                    db.execute('UPDATE redtag_appsheet_links SET source_status=? WHERE source_key=?', (mapped['status'], link['source_key']))
                continue
            report['updated'] += 1
            if dry_run:
                continue
            update_finding(db, current, link, mapped, before, after, digest, now)
            continue
        clash = db.execute('SELECT 1 FROM redtag_findings WHERE red_tag_id=? UNION SELECT 1 FROM redtag_deletions WHERE red_tag_id=?',
                           (mapped['red_tag_id'], mapped['red_tag_id'])).fetchone()
        if clash:
            report['conflicts'].append(mapped['red_tag_id'])
            continue
        report['created'] += 1
        if dry_run:
            continue
        photo, mime = before or (PLACEHOLDER, 'image/png')
        request_key = 'appsheet-' + re.sub(r'[^a-zA-Z0-9-]', '-', mapped['source_key'])
        printed_at = epoch(mapped['printed_date']) if mapped['printed_date'] else None
        cursor = db.execute('''INSERT INTO redtag_findings(red_tag_id,user_id,finding_date,section,pic,machine,hazard,
            type_of_stop,rank,recommendation,status,issued_by,photo,photo_mime,request_key,request_json,created_at,
            printed_at,printed_by,assigned_user_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (mapped['red_tag_id'], owner, mapped['finding_date'], mapped['section'], mapped['pic'], mapped['machine'],
             mapped['hazard'], mapped['type_of_stop'], mapped['rank'], mapped['recommendation'], mapped['status'],
             '', photo, mime, request_key, digest, epoch(mapped['finding_date']), printed_at,
             ISSUER if printed_at else None, assigned_user(db, mapped['section'], mapped['assignee'])))
        finding_id = cursor.lastrowid
        db.execute('INSERT INTO redtag_updates(finding_id,actor,status,note,created_at) VALUES(?,?,?,?,?)',
                   (finding_id, ISSUER, 'Open', 'Imported from AppSheet (Record Key ' + (mapped['record_key'] or 'none') + ').',
                    epoch(mapped['finding_date'])))
        add_closing_history(db, finding_id, mapped, after)
        db.execute('INSERT INTO redtag_appsheet_links(source_key,record_key,red_tag_id,finding_id,row_hash,after_file,synced_at,source_status) VALUES(?,?,?,?,?,?,?,?)',
                   (mapped['source_key'], mapped['record_key'], mapped['red_tag_id'], finding_id, digest,
                    mapped['after_file'] if after else '', now, mapped['status']))
    return report


def update_finding(db, current, link, mapped, before, after, digest, now):
    """AppSheet change wins: copy the row's fields onto the SHE finding and record it in history.
    The status is copied only when it changed in AppSheet; otherwise the one set in SHE stays."""
    source_status = mapped['status']
    if link['source_status'] is None:  # linked before statuses were remembered: only a closed row can change it
        same_status = source_status not in ('Resolved', 'Closed')
    else:
        same_status = source_status == link['source_status']
    if same_status:
        mapped = dict(mapped, status=current['status'])
    fields = dict(red_tag_id=mapped['red_tag_id'], finding_date=mapped['finding_date'], section=mapped['section'],
                  pic=mapped['pic'], machine=mapped['machine'], hazard=mapped['hazard'],
                  type_of_stop=mapped['type_of_stop'], rank=mapped['rank'], recommendation=mapped['recommendation'],
                  status=mapped['status'])
    if fields['red_tag_id'] != current['red_tag_id'] and db.execute(
            'SELECT 1 FROM redtag_findings WHERE red_tag_id=? AND id<>?', (fields['red_tag_id'], current['id'])).fetchone():
        fields['red_tag_id'] = current['red_tag_id']
        LOG.warning('AppSheet renamed %s to %s, which is already used in SHE; kept the old ID.', current['red_tag_id'], mapped['red_tag_id'])
    if before:
        fields.update(photo=before[0], photo_mime=before[1])
    if mapped['printed_date'] and not current['printed_at']:
        fields.update(printed_at=epoch(mapped['printed_date']), printed_by=ISSUER)
    if current['status'] in ('Resolved', 'Closed') or mapped['status'] in ('Resolved', 'Closed'):
        assignee = current['assigned_user_id']  # closed findings keep their assignee, as in SHE
    else:
        assignee = assigned_user(db, mapped['section'], mapped['assignee'])
    fields['assigned_user_id'] = assignee
    changed = [k for k in fields if k not in ('photo', 'photo_mime') and current[k] != fields[k]]
    db.execute('UPDATE redtag_findings SET ' + ','.join(k + '=?' for k in fields) + ',revision=revision+1,request_json=? WHERE id=?',
               (*fields.values(), digest, current['id']))
    new_after = after and mapped['after_file'] != link['after_file']
    if new_after or (mapped['status'] != current['status'] and mapped['status'] in ('Resolved', 'Closed')):
        add_closing_history(db, current['id'], mapped, after if new_after else None)
    else:
        labels = [k.replace('_', ' ') for k in changed if k not in ('assigned_user_id', 'printed_at', 'printed_by')]
        note = 'Updated from AppSheet' + (': ' + ', '.join(labels) if labels else '') + '.'
        db.execute('INSERT INTO redtag_updates(finding_id,actor,status,note,created_at) VALUES(?,?,?,?,?)',
                   (current['id'], ISSUER, mapped['status'], note, now))
    db.execute('UPDATE redtag_appsheet_links SET source_key=?,record_key=?,red_tag_id=?,row_hash=?,after_file=?,synced_at=?,source_status=? WHERE source_key=?',
               (mapped['source_key'], mapped['record_key'], fields['red_tag_id'], digest,
                mapped['after_file'] if new_after else link['after_file'], now, source_status, link['source_key']))


def sync(database, source=None, photos_dir=None, dry_run=False):
    source = source or os.environ.get(CSV_URL_ENV, '').strip()
    if not source:
        raise ValueError('Set ' + CSV_URL_ENV + ' to the published AppSheet Main CSV link.')
    photos_dir = photos_dir or os.environ.get(PHOTOS_ENV, '').strip() or DEFAULT_PHOTOS_DIR
    rows = read_rows(source)
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        report = import_rows(db, rows, photos_dir, dry_run)
        if dry_run:
            db.rollback()
    return report


def log_report(report):
    if report['created'] or report['updated'] or report['conflicts'] or report['errors']:
        LOG.warning('AppSheet Red Tag sync: %s', json.dumps(report))


def configured():
    return bool(os.environ.get(CSV_URL_ENV, '').strip())


def run_sync(database, stop):
    """Background sync while SHE_APPSHEET_CSV_URL is set. Remove the setting after the switch-over."""
    if not configured():
        return
    minutes = max(1, int(os.environ.get('SHE_APPSHEET_SYNC_MINUTES', '10') or 10))
    while not stop.is_set():
        try:
            log_report(sync(database))
        except Exception:
            LOG.exception('AppSheet Red Tag sync failed; it will retry.')
        if stop.wait(minutes * 60):
            break


def main(argv):
    import argparse
    import server
    parser = argparse.ArgumentParser(description='Import AppSheet Red Tag records into SHE Digital.')
    parser.add_argument('--csv', help='Published CSV link or local CSV file (default: ' + CSV_URL_ENV + ')')
    parser.add_argument('--photos', help='Folder with the AppSheet Main_Images files (default: ' + PHOTOS_ENV + ')')
    parser.add_argument('--dry-run', action='store_true', help='Show what would change without writing anything.')
    args = parser.parse_args(argv)
    server.init_db()
    report = sync(server.database, args.csv, args.photos, args.dry_run)
    print(json.dumps(report, indent=2))
    return 1 if report['errors'] else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
