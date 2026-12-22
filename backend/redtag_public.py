"""No-login PIC updates from the QR on a printed red tag.

Each printed QR holds /tag/<id>/<signature>. The signature is an HMAC of the finding id with
a key kept in the database, so a link opens only its own tag and ids cannot be guessed.
Anyone holding the tag can read it; sending an action with an after photo closes the tag.
"""
import binascii
import hashlib
import hmac
import re
import secrets
import time
from threading import Lock

import redtag

SIGNATURE = 24  # hex characters (96 bits)
PATH = re.compile(r'/api/public/red-tags/(\d{1,12})/([0-9a-f]{%d})(/photo|/updates|/updates/(\d{1,12})/photo|/media/(\d{1,12}))?' % SIGNATURE)
RATE_LOCK = Lock()
ATTEMPTS = {}
PIC_STATUSES = ('In progress', 'Closed')


def init(db):
    db.execute('CREATE TABLE IF NOT EXISTS redtag_link_key (id INTEGER PRIMARY KEY CHECK(id=1), secret TEXT NOT NULL)')
    db.execute('INSERT OR IGNORE INTO redtag_link_key(id,secret) VALUES(1,?)', (secrets.token_hex(32),))


def sign(db, finding_id):
    secret = db.execute('SELECT secret FROM redtag_link_key WHERE id=1').fetchone()[0]
    return hmac.new(bytes.fromhex(secret), b'red-tag:%d' % int(finding_id), hashlib.sha256).hexdigest()[:SIGNATURE]


def link(db, finding_id):
    base = redtag.finding_link(finding_id).split('/#/')[0]
    return f'{base}/tag/{int(finding_id)}/{sign(db, finding_id)}'


def lookup(h, db, path):
    match = PATH.fullmatch(path)
    row = None
    if match and hmac.compare_digest(match[2], sign(db, match[1])):
        row = db.execute('SELECT * FROM redtag_findings WHERE id=?', (int(match[1]),)).fetchone()
    if not row:
        h.error_json(404, 'This red tag link is not valid. Ask SHE for a new printed tag.')
        return None, None
    return row, match


def get(h, db, path):
    row, match = lookup(h, db, path)
    if not row:
        return
    if match[3] == '/photo':
        redtag.send_bytes(h, row['photo'], row['photo_mime'])
    elif match[4]:
        photo = db.execute('SELECT after_photo,after_mime FROM redtag_updates WHERE id=? AND finding_id=?', (int(match[4]), row['id'])).fetchone()
        if photo and photo['after_photo']:
            redtag.send_bytes(h, photo['after_photo'], photo['after_mime'])
        else:
            h.error_json(404, 'Photo not found.')
    elif match[5]:
        redtag.send_media(h, db, row['id'], int(match[5]))
    elif match[3]:
        h.error_json(404, 'Not found.')
    else:
        fields = ('id', 'red_tag_id', 'finding_date', 'section', 'machine', 'pic', 'hazard', 'recommendation', 'type_of_stop', 'rank', 'status', 'revision', 'return_note')
        base = '/api/public/red-tags/' + match[1] + '/' + match[2]
        before, updates = redtag.updates_with_media(db, row['id'], base, 'id,actor,status,note,created_at')
        h.send_json(200, dict(finding=dict({k: row[k] for k in fields}, media=before), updates=updates))


def post(h, db, path, data):
    row, match = lookup(h, db, path)
    if not row:
        return
    if match[3] != '/updates':
        h.error_json(404, 'Not found.')
        return
    with RATE_LOCK:
        now, ip = time.time(), h.client_address[0]
        for key in list(ATTEMPTS):
            ATTEMPTS[key] = [t for t in ATTEMPTS[key] if now - t < 600]
            if not ATTEMPTS[key]:
                del ATTEMPTS[key]
        if len(ATTEMPTS.get(ip, [])) >= 30 or len(ATTEMPTS) >= 10000:
            h.error_json(429, 'Too many updates. Try again in a few minutes.')
            return
        ATTEMPTS.setdefault(ip, []).append(now)
    try:
        status, note, name = data.get('status'), data.get('note'), data.get('name')
        if status not in PIC_STATUSES:
            raise ValueError('Choose a valid status.')
        if not isinstance(note, str) or not 1 <= len(note.strip()) <= 2000:
            raise ValueError('Describe what was done (up to 2,000 characters).')
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
            raise ValueError('Add your name (up to 80 characters).')
        photos, video = redtag.evidence(data, 'after_photos', 'after_video', 'after_photo')
        raw, mime = photos[0] if photos else (None, None)
        if status == 'Closed' and not raw:
            raise ValueError('Add an after photo to close this red tag.')
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT * FROM redtag_findings WHERE id=?', (row['id'],)).fetchone()
        if row['status'] in ('Resolved', 'Closed'):
            h.error_json(409, 'This red tag is already closed.')
            return
        if type(data.get('revision')) is not int or data['revision'] != row['revision']:
            h.error_json(409, 'Someone else updated this red tag. Reload the page and send again.')
            return
        db.execute('UPDATE redtag_findings SET status=?,return_note=NULL,revision=revision+1 WHERE id=?', (status, row['id']))
        cursor = db.execute('INSERT INTO redtag_updates(finding_id,actor,status,note,created_at,after_photo,after_mime) VALUES(?,?,?,?,?,?,?)',
                   (row['id'], name.strip() + ' (via QR)', status, note.strip(), int(time.time()), raw, mime))
        redtag.save_media(db, row['id'], cursor.lastrowid, 'after', photos[1:], video)
        db.commit()
        h.send_json(200, dict(ok=True))
    except (ValueError, TypeError, KeyError, binascii.Error) as error:
        h.error_json(400, str(error))
