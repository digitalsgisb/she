"""SHE Digital web server and small SQLite-backed account service."""

from __future__ import annotations

import getpass
import base64
import binascii
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import sys
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer as BaseThreadingHTTPServer
from pathlib import Path
from threading import Event, Lock, Thread
from urllib.parse import parse_qs, quote, urlsplit

from cmms_bridge import CmmsError, bridge
import reporting
import finding_orders
import patrol_cards
import access
import she_statistics
import she_monitoring
import redtag
import redtag_public
import appsheet_redtag
import flood_alerts
import flood_weather
import safety_calendar
import legacy_css


BACKEND = Path(__file__).resolve().parent
ROOT = BACKEND.parent
WEB = ROOT / "web"
DB_PATH = Path(os.environ.get("SAFETY_DB_PATH", str(ROOT / "data" / "safety.db")))
def patrol_files() -> Path:
    return DB_PATH.parent / "patrol-attachments"
PATROL_GROUPS = {
    "general": 5, "machinery": 4, "ppe": 2, "hazards": 9, "others": 3,
}
PATROL_STATUSES = {"ok", "not_ok", "na"}
PATROL_EXTENSIONS = {".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".pdf",
                     ".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic",
                     ".mp4", ".mov", ".webm", ".mp3", ".wav", ".m4a"}
MAX_PATROL_FILE = 1_000_000_000
PORT = int(os.environ.get("PORT", "8000"))
# Sign-in never times out: a session lasts 400 days (the longest cookie lifetime browsers keep) and
# slides forward at most once a day whenever it is used, so only signing out, a password change or
# account deactivation ends it.
SESSION_SECONDS = 400 * 24 * 60 * 60
SESSION_RENEW_AFTER = 24 * 60 * 60
HASH_ITERATIONS = 600_000
USERNAME_RE = re.compile(r"^[a-zA-Z0-9._-]{3,32}$")
FAILED_LOGINS: dict[tuple[str, str], list[float]] = {}
LOGIN_LOCK = Lock()
COOKIE_NAME = "safety_session"


def attachment_limit(update_id):
    return 10 if update_id else 40


def not_ok_without_photo(db, patrol_id, template, answers):
    """Labels of NOT OK status items that have no photo attached to that item."""
    photographed = {r['question_id'] for r in db.execute(
        "SELECT DISTINCT question_id FROM patrol_attachments WHERE patrol_id=? AND update_id IS NULL AND mime_type LIKE 'image/%'", (patrol_id,))}
    return [q['label'] for q in template['questions'] if q['type'] == 'status' and answers.get(q['id']) == 'not_ok' and q['id'] not in photographed]


def patrol_date(value, user, now):
    """Executives may record a past patrol (YYYY-MM-DDTHH:MM, Malaysia time); others always use now."""
    if value in (None, ''):
        return now
    if user['role'] not in ('admin', 'executive'):
        raise ValueError('Only SHE executives can enter a past patrol date.')
    if not isinstance(value, str) or not re.fullmatch(r'20\d{2}-\d{2}-\d{2}T\d{2}:\d{2}', value):
        raise ValueError('Choose a valid patrol date and time.')
    try:
        moment = datetime.strptime(value, '%Y-%m-%dT%H:%M').replace(tzinfo=timezone(timedelta(hours=8)))
    except ValueError as error:
        raise ValueError('Choose a valid patrol date and time.') from error
    stamp = int(moment.timestamp())
    if stamp > now + 300:
        raise ValueError('The patrol date cannot be in the future.')
    return stamp


@contextmanager
def database():
    connection = sqlite3.connect(DB_PATH, timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


class ThreadingHTTPServer(BaseThreadingHTTPServer):
    """Include flood health checks in both laptop preview and deployed startup."""

    def serve_forever(self, poll_interval=0.5):
        stop = Event()
        health = Thread(target=flood_alerts.run_health_checks, args=(database, stop),
                        name="flood-device-health", daemon=True)
        health.start()
        try:
            super().serve_forever(poll_interval)
        finally:
            stop.set()
            health.join(timeout=1)


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with database() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                display_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin', 'executive', 'user', 'safety_committee', 'redtag_pic')),
                active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                csrf_token TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS sessions_user_id ON sessions(user_id);
            CREATE TABLE IF NOT EXISTS patrols (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id),
                inspector_name TEXT NOT NULL,
                answers_json TEXT NOT NULL,
                rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 3),
                remarks TEXT NOT NULL DEFAULT '',
                created_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS patrols_created_at ON patrols(created_at DESC);
            CREATE TABLE IF NOT EXISTS patrol_templates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id),
                definition_json TEXT NOT NULL,
                revision INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS patrol_default_template (
                id INTEGER PRIMARY KEY CHECK (id=0),
                definition_json TEXT NOT NULL,
                revision INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS patrol_updates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                patrol_id INTEGER NOT NULL REFERENCES patrols(id),
                user_id INTEGER NOT NULL REFERENCES users(id),
                message TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS patrol_updates_patrol ON patrol_updates(patrol_id,created_at,id);
            CREATE TABLE IF NOT EXISTS patrol_attachments (
                id TEXT PRIMARY KEY,
                patrol_id INTEGER NOT NULL REFERENCES patrols(id) ON DELETE CASCADE,
                filename TEXT NOT NULL,
                mime_type TEXT NOT NULL,
                size INTEGER NOT NULL,
                created_at INTEGER NOT NULL
            );
            """
        )
        db.execute('INSERT OR IGNORE INTO patrol_default_template(id,definition_json) VALUES(0,?)',
                   ((BACKEND / 'patrol-default.json').read_text(encoding='utf-8'),))
        reporting.init(db)
        reporting.init_air_leak(db)
        reporting.init_water_leak(db)
        reporting.init_stagnant_water(db)
        reporting.reporting_alerts.init(db)
        she_monitoring.init(db)
        redtag.init(db)
        redtag_public.init(db)
        appsheet_redtag.init(db)
        safety_calendar.init(db)
        for table, column, definition in [
            ('patrols', 'template_json', "TEXT NOT NULL DEFAULT 'null'"),
            ('patrols', 'completed', 'INTEGER NOT NULL DEFAULT 1'),
            ('patrols', 'item_remarks_json', "TEXT NOT NULL DEFAULT '{}'"),
            ('patrols', 'followup_status', "TEXT NOT NULL DEFAULT 'open'"),
            ('patrols', 'entered_at', 'INTEGER'),
            ('patrol_attachments', 'question_id', "TEXT NOT NULL DEFAULT ''"),
            ('patrol_attachments', 'update_id', 'INTEGER REFERENCES patrol_updates(id)'),
            ('patrol_updates', 'item_key', "TEXT NOT NULL DEFAULT ''"),
        ]:
            if column not in {row['name'] for row in db.execute(f'PRAGMA table_info({table})')}:
                db.execute(f'ALTER TABLE {table} ADD COLUMN {column} {definition}')
        db.commit()
        schema = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='users'").fetchone()[0]
        if "'redtag_pic'" not in schema:
            # Expand the role CHECK on existing installations. Rebuild only that table,
            # keeping IDs so sessions and patrols continue to refer to the same users.
            db.execute("PRAGMA foreign_keys=OFF")
            try:
                db.execute("BEGIN IMMEDIATE")
                db.execute("CREATE TABLE users_new (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE COLLATE NOCASE, "
                           "display_name TEXT NOT NULL, password_hash TEXT NOT NULL, "
                           "role TEXT NOT NULL CHECK (role IN ('admin', 'executive', 'user', 'safety_committee', 'redtag_pic')), "
                           "active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)), created_at INTEGER NOT NULL, feature_access TEXT)")
                columns = "id,username,display_name,password_hash,role,active,created_at"
                if "feature_access" in {r["name"] for r in db.execute("PRAGMA table_info(users)")}:
                    columns += ",feature_access"
                db.execute(f"INSERT INTO users_new ({columns}) SELECT {columns} FROM users")
                db.execute("DROP TABLE users")
                db.execute("ALTER TABLE users_new RENAME TO users")
                if db.execute("PRAGMA foreign_key_check").fetchone():
                    raise sqlite3.IntegrityError("Account migration failed foreign key check")
                db.commit()
            except Exception:
                db.rollback()
                raise
            finally:
                db.execute("PRAGMA foreign_keys=ON")
        if "feature_access" not in {r["name"] for r in db.execute("PRAGMA table_info(users)")}:
            db.execute("ALTER TABLE users ADD COLUMN feature_access TEXT")
        if "deleted_at" not in {r["name"] for r in db.execute("PRAGMA table_info(users)")}:
            db.execute("ALTER TABLE users ADD COLUMN deleted_at INTEGER")
        flood_alerts.init_db(db)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, HASH_ITERATIONS)
    return f"pbkdf2_sha256${HASH_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, rounds, salt, stored = encoded.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), int(rounds))
        return hmac.compare_digest(actual, bytes.fromhex(stored))
    except (ValueError, TypeError):
        return False


def public_user(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "role": row["role"],
        "active": bool(row["active"]),
        "created_at": row["created_at"],
        "features": access.features(row),
    }


def valid_password(password: object) -> bool:
    return isinstance(password, str) and 12 <= len(password) <= 128 and len(password.encode("utf-8")) <= 512


def create_first_admin() -> None:
    init_db()
    with database() as db:
        if db.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            raise SystemExit("Accounts already exist. Use the User Management page to add users.")
    username = input("Admin username (3–32 letters, numbers, . _ -): ").strip().lower()
    display_name = input("Display name: ").strip()
    password = getpass.getpass("Password (at least 12 characters): ")
    confirmation = getpass.getpass("Confirm password: ")
    if not USERNAME_RE.fullmatch(username) or not 1 <= len(display_name) <= 80:
        raise SystemExit("Invalid username or display name.")
    if not valid_password(password) or password != confirmation:
        raise SystemExit("Passwords must match and contain 12–128 characters.")
    with database() as db:
        db.execute(
            "INSERT INTO users(username,display_name,password_hash,role,active,created_at) VALUES(?,?,?,?,1,?)",
            (username, display_name, hash_password(password), "admin", int(time.time())),
        )
    print(f"Admin account '{username}' created.")


class Handler(BaseHTTPRequestHandler):
    server_version = "SHEDigital/1.0"

    def security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")

    def send_json(self, status: int, payload: dict | list, extra_headers: dict[str, str] | None = None) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.security_headers()
        headers = dict(extra_headers or {})
        renew = getattr(self, "_renew_token", None)
        self._renew_token = None
        if renew and "Set-Cookie" not in headers:
            headers["Set-Cookie"] = self.cookie_header(renew)
        for key, value in headers.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def error_json(self, status: int, message: str) -> None:
        self.send_json(status, {"error": message})

    def read_json(self) -> dict | None:
        if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
            self.error_json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Use application/json.")
            return None
        try:
            length = int(self.headers.get("Content-Length", "0"))
            limit = 7_000_000 if re.fullmatch(r"/api/cmms/work-orders/[a-zA-Z0-9-]+/attachments", urlsplit(self.path).path) else 16_384
            if urlsplit(self.path).path.startswith(('/api/patrol-templates', '/api/patrols')):
                limit = 600_000
            if urlsplit(self.path).path.startswith(('/api/red-tags', '/api/public/red-tags/')):
                # Up to five 2 MB photos and one 25 MB video, base64-encoded, plus the form fields.
                limit = 48_000_000
            if urlsplit(self.path).path.startswith('/api/reporting/'):
                limit = 9_000_000
            if urlsplit(self.path).path == '/api/reporting/submit':
                # Three 10 MB photos expand to 40 MB in base64; allow form metadata too.
                limit = 41_000_000
            if length < 2 or length > limit:
                raise ValueError
            value = json.loads(self.rfile.read(length))
            if not isinstance(value, dict):
                raise ValueError
            return value
        except (ValueError, json.JSONDecodeError):
            self.error_json(HTTPStatus.BAD_REQUEST, "Invalid request data.")
            return None

    def same_origin(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True  # Non-browser clients still need the CSRF token.
        parsed = urlsplit(origin)
        host = self.headers.get("Host", "").lower()
        return parsed.scheme in ("http", "https") and parsed.netloc.lower() == host

    def secure_cookie(self) -> bool:
        host = self.headers.get("Host", "").split(":", 1)[0].lower()
        return host not in ("localhost", "127.0.0.1", "[::1]")

    def cookie_header(self, token: str, clear: bool = False) -> str:
        value = f"{COOKIE_NAME}={token}; HttpOnly; SameSite=Strict; Path=/"
        if self.secure_cookie():
            value += "; Secure"
        if clear:
            value += "; Max-Age=0"
        else:
            value += f"; Max-Age={SESSION_SECONDS}"
        return value

    def session(self, db: sqlite3.Connection) -> tuple[sqlite3.Row, sqlite3.Row] | None:
        self._renew_token = None
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except Exception:
            return None
        if COOKIE_NAME not in cookies:
            return None
        token = cookies[COOKIE_NAME].value
        if len(token) != 64 or not re.fullmatch(r"[0-9a-f]{64}", token):
            return None
        row = db.execute(
            "SELECT s.*,u.id AS uid,u.username,u.display_name,u.password_hash,u.role,u.active,u.created_at AS user_created_at "
            "FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires_at>? AND u.active=1",
            (hashlib.sha256(token.encode()).hexdigest(), int(time.time())),
        ).fetchone()
        if not row:
            return None
        now = int(time.time())
        if row["expires_at"] - now < SESSION_SECONDS - SESSION_RENEW_AFTER:
            db.execute("UPDATE sessions SET expires_at=? WHERE token_hash=?", (now + SESSION_SECONDS, row["token_hash"]))
            db.commit()
            self._renew_token = token
        user = db.execute("SELECT * FROM users WHERE id=?", (row["uid"],)).fetchone()
        return user, row

    def authorize(self, db: sqlite3.Connection, admin: bool = False, csrf: bool = False) -> tuple[sqlite3.Row, sqlite3.Row] | None:
        session = self.session(db)
        if not session:
            self.error_json(HTTPStatus.UNAUTHORIZED, "Please sign in.")
            return None
        user, details = session
        feature = access.route_feature(urlsplit(self.path).path)
        allowed = access.features(user)
        if feature and feature not in allowed and not (feature == "red-tag" and "red-tag-pic" in allowed):
            self.error_json(403, "You do not have access to this feature.")
            return None
        if user["role"] == "safety_committee" and not self.committee_allows():
            self.error_json(403, "Safety Committee accounts can use Red Tag and Air Leak only.")
            return None
        if user["role"] == access.PIC_ROLE and not access.pic_allows(urlsplit(self.path).path, self.command):
            self.error_json(403, "Red Tag PIC accounts can follow up red tags only.")
            return None
        if admin and user["role"] not in ("admin", "executive"):
            self.error_json(HTTPStatus.FORBIDDEN, "Admin access required.")
            return None
        if csrf and not hmac.compare_digest(self.headers.get("X-CSRF-Token", ""), details["csrf_token"]):
            self.error_json(HTTPStatus.FORBIDDEN, "Session verification failed. Refresh the page and retry.")
            return None
        return session

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == flood_alerts.ALERTS_PATH:
            with database() as db:
                if self.authorize(db):
                    flood_alerts.list_alerts(self, db)
            return
        if path == flood_alerts.NOTIFICATIONS_PATH:
            with database() as db:
                if self.authorize(db):
                    flood_alerts.list_notifications(self, db)
            return
        if path == flood_alerts.PUSH_PATH:
            with database() as db:
                if self.authorize(db):
                    self.send_json(200, reporting.reporting_alerts.push_config(db))
            return
        if path == flood_weather.PATH:
            with database() as db:
                if not self.authorize(db):
                    return
            self.send_json(200, {"forecast": flood_weather.cache.get()})
            return
        module_match = re.fullmatch(r'/api/workspace/modules/(red-tag|hiyari-hatto|air-leak)', path)
        if module_match:
            with database() as db:
                session = self.authorize(db)
                if session:
                    finding_orders.module_summary(self, db, module_match[1], session[0])
            return
        if path.startswith('/api/finding-orders/') or path == '/api/workspace/overview':
            with database() as db:
                session = self.authorize(db)
                if session:
                    if path == '/api/workspace/overview':
                        finding_orders.overview(self, db, session[0])
                    else:
                        finding_orders.handle(self, db, path, 'GET', {}, session[0], patrol_files())
            return
        if path.startswith('/api/she-monitoring/'):
            with database() as db:
                session = self.authorize(db)
                if session:
                    she_monitoring.get(self, db, path, session[0])
            return
        if path.startswith('/api/public/red-tags/'):
            with database() as db:
                redtag_public.get(self, db, path)
            return
        if path == safety_calendar.PREFIX or path.startswith(safety_calendar.PREFIX + '/'):
            with database() as db:
                session = self.authorize(db)
                if session:
                    safety_calendar.get(self, db, path, session[0])
            return
        if path.startswith("/api/red-tags"):
            with database() as db:
                session = self.authorize(db)
                if session:
                    redtag.get(self, db, path, session[0])
            return
        if path.startswith('/api/reporting/'):
            with database() as db:
                reporting.get(self, db, path)
            return
        if path == "/healthz":
            body = b"ok"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/setup-status":
            with database() as db:
                needs_admin = db.execute("SELECT 1 FROM users LIMIT 1").fetchone() is None
            self.send_json(200, {"needs_admin": needs_admin})
            return
        if path == "/api/session":
            with database() as db:
                session = self.authorize(db)
                if session:
                    self.send_json(200, {"user": public_user(session[0]), "csrf_token": session[1]["csrf_token"]})
            return
        if path == "/api/users":
            with database() as db:
                if self.authorize(db, admin=True):
                    actor = self.session(db)[0]
                    users = db.execute("SELECT * FROM users WHERE deleted_at IS NULL AND (role IN ('user','redtag_pic') OR ?='admin') ORDER BY created_at DESC,id DESC", (actor["role"],)).fetchall()
                    self.send_json(200, {"users": [public_user(user) for user in users]})
            return
        if path == '/api/patrol-templates':
            with database() as db:
                if self.authorize(db):
                    default = db.execute('SELECT * FROM patrol_default_template WHERE id=0').fetchone()
                    templates = [dict(id=0, user_id=None, is_default=True, revision=default['revision'], **json.loads(default['definition_json']))]
                    templates.extend(dict(id=row['id'], user_id=row['user_id'], revision=row['revision'], **json.loads(row['definition_json'])) for row in db.execute('SELECT * FROM patrol_templates ORDER BY id DESC'))
                    self.send_json(200, {'templates': templates})
            return
        if path == '/api/patrols/summary':
            with database() as db:
                session = self.authorize(db)
                if session:
                    self.patrol_summary(db, session[0])
            return
        if path == '/api/patrols/findings':
            with database() as db:
                session = self.authorize(db)
                if session:
                    self.patrol_findings(db, session[0])
            return
        if path in ('/api/patrols/statistics','/api/patrols/statistics/records'):
            with database() as db:
                session = self.authorize(db)
                if session:
                    she_statistics.get(self, db, session[0], 'patrol')
            return
        if path == "/api/patrols" or re.fullmatch(r"/api/patrols/\d+(?:/attachments/[0-9a-f]{32})?", path):
            with database() as db:
                session = self.authorize(db)
                if session:
                    self.patrol_get(db, path, session[0])
            return
        if path.startswith("/api/cmms/"):
            with database() as db:
                if self.authorize(db):
                    self.cmms_get(path)
            return
        assets = {"/": WEB / "index.html", "/index.html": WEB / "index.html", "/styles.css": WEB / "styles.css", "/script.js": WEB / "script.js", "/patrol.js": WEB / "patrol.js", "/cmms-ui.js": WEB / "cmms-ui.js", "/favicon.svg": WEB / "favicon.svg", "/manifest.webmanifest": WEB / "manifest.webmanifest", "/sw.js": WEB / "sw.js"}
        assets.update({"/statistics-ui.js": WEB / "statistics-ui.js", "/statistics.css": WEB / "statistics.css"})
        assets["/finding-detail.js"] = WEB / "finding-detail.js"
        assets.update({"/patrol-tracker.js": WEB / "patrol-tracker.js", "/patrol-tracker.css": WEB / "patrol-tracker.css",
                       "/redtag-tracker.js": WEB / "redtag-tracker.js", "/redtag-tracker.css": WEB / "redtag-tracker.css",
                       "/redtag-monthly.js": WEB / "redtag-monthly.js", "/redtag-print-page.js": WEB / "redtag-print-page.js", "/media-picker.js": WEB / "media-picker.js", "/redtag-monthly.css": WEB / "redtag-monthly.css"})
        assets.update({"/glass.css": WEB / "glass.css", "/bottom-nav.js": WEB / "bottom-nav.js"})
        assets.update({"/design-system.css": WEB / "design-system.css", "/design-system.js": WEB / "design-system.js"})
        assets["/air-leak-ui.js"] = WEB / "air-leak-ui.js"
        assets['/module-home-ui.js'] = WEB / 'module-home-ui.js'
        assets['/reporting-alerts.js'] = WEB / 'reporting-alerts.js'
        assets['/reporting-push/sw.js'] = WEB / 'reporting-push-sw.js'
        assets['/flood-push/sw.js'] = WEB / 'reporting-push-sw.js'
        assets['/calendar-push/sw.js'] = WEB / 'reporting-push-sw.js'
        assets["/redtag-print.js"] = WEB / "redtag-print.js"
        assets.update({"/safety-calendar.js": WEB / "safety-calendar.js", "/safety-calendar.css": WEB / "safety-calendar.css"})
        assets.update({'/monitoring-ui.js': WEB / 'monitoring-ui.js', '/monitoring.css': WEB / 'monitoring.css',
                       '/templates/hiyari-hatto.pdf': WEB / 'public' / 'templates' / 'hiyari-hatto.pdf'})
        assets.update({"/redtag-ui.js": WEB / "redtag-ui.js", "/redtag.css": WEB / "redtag.css"})
        assets.update({'/report': WEB / 'report.html', '/report/': WEB / 'report.html',
                       '/report.html': WEB / 'report.html', '/reporting-ui.js': WEB / 'reporting-ui.js',
                       '/reporting.css': WEB / 'reporting.css'})
        assets.update({'/tag.js': WEB / 'tag.js', '/tag.css': WEB / 'tag.css'})
        if re.fullmatch(r'/tag/\d{1,12}/[0-9a-f]{24}', path):
            assets[path] = WEB / 'tag.html'
        if re.fullmatch(r"/brand/[1-4]\.png|/icons/(?:icon-192|icon-512|maskable-512|apple-touch-icon)\.png", path):
            assets[path] = WEB / "public" / path.lstrip("/")
        file = assets.get(path)
        if not file or not file.is_file():
            self.error_json(404, "Not found.")
            return
        is_css = file.suffix == ".css"
        # Chrome 109 (Windows 7/8) and other pre-oklch browsers get sRGB-only stylesheets.
        body = legacy_css.legacy_bytes(file) if is_css and legacy_css.needs_legacy(self.headers.get("User-Agent")) else file.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(file.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if is_css:
            self.send_header("Vary", "User-Agent")
        self.security_headers()
        self.end_headers()
        self.wfile.write(body)

    def committee_allows(self) -> bool:
        with database() as db:
            return access.committee_allows(urlsplit(self.path).path, self.command, db)

    def cmms_plant(self) -> str:
        return parse_qs(urlsplit(self.path).query).get("plant", ["port-klang"])[0]

    def cmms_get(self, path: str) -> None:
        try:
            if path == "/api/cmms/config":
                if not bridge.configured:
                    self.send_json(200, {"configured": False, "plants": []})
                else:
                    plants = bridge.plants()
                    push = bridge.call("/api/push/config", plant=plants[0])
                    self.send_json(200, {"configured": True, "plants": plants, "push": push})
                return
            plant = self.cmms_plant()
            if path == "/api/cmms/master-data":
                data = bridge.call("/api/master-data", plant=plant)
                self.send_json(200, {key: [row for row in data.get(key, []) if row.get("department") == "SHE"] for key in ("sections", "machines", "issueCategories")})
                return
            if path == "/api/cmms/work-orders":
                orders = bridge.call("/api/work-orders", plant=plant)
                self.send_json(200, [order for order in orders if order.get("responsibleDepartment") == "SHE"])
                return
            if path == "/api/cmms/notifications":
                user_id = bridge.identity()["id"]
                orders = bridge.call("/api/work-orders", plant=plant)
                ids = {order["id"] for order in orders if order.get("responsibleDepartment") == "SHE"}
                notices = bridge.call(f"/api/notifications?userId={quote(user_id)}", plant=plant)
                self.send_json(200, [notice for notice in notices if notice.get("workOrderId") in ids])
                return
            match = re.fullmatch(r"/api/cmms/work-orders/([a-zA-Z0-9-]+)", path)
            if match:
                self.send_json(200, bridge.she_order(match.group(1), plant))
                return
            media = re.fullmatch(r"/api/cmms/media/([a-zA-Z0-9-]+)/([a-zA-Z0-9._-]+)", path)
            if media:
                detail = bridge.she_order(media.group(1), plant)
                expected = f"/uploads/work-orders/{media.group(1)}/{media.group(2)}"
                if not any(attachment.get("url", "").split("?", 1)[0] == expected for attachment in detail.get("attachments", [])):
                    raise CmmsError(404, "Image not found.")
                data, mime = bridge.call(f"/uploads/work-orders/{media.group(1)}/{media.group(2)}", plant=plant, binary=True)
                if not mime.startswith("image/"):
                    raise CmmsError(404, "Image not found.")
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.security_headers()
                self.end_headers()
                self.wfile.write(data)
                return
            self.error_json(404, "Not found.")
        except CmmsError as error:
            self.error_json(error.status, str(error))

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        if path in (flood_alerts.ALERTS_PATH, flood_alerts.STATUS_PATH):
            if self.authorize_flood_device():
                data = self.read_json()
                if data is not None:
                    with database() as db:
                        if path == flood_alerts.STATUS_PATH:
                            flood_alerts.report_status(self, db, data)
                        else:
                            flood_alerts.receive(self, db, data)
            return
        if re.fullmatch(r"/api/patrols/\d+/attachments", path):
            if not self.same_origin():
                self.error_json(403, "Origin verification failed.")
                return
            with database() as db:
                session = self.authorize(db, csrf=True)
                if session:
                    self.patrol_upload(db, path, session[0])
            return
        self.change_request("POST")

    def authorize_flood_device(self) -> bool:
        if not self.same_origin():
            self.error_json(403, "Origin verification failed.")
            return False
        return flood_alerts.authorize_device(self)

    def do_PATCH(self) -> None:
        self.change_request("PATCH")

    def do_DELETE(self) -> None:
        if not re.fullmatch(r'/api/red-tags/\d+|/api/safety-calendar/events/\d+|/api/users/\d+', urlsplit(self.path).path):
            self.error_json(404, 'Not found.')
            return
        self.change_request('DELETE')

    def change_request(self, method: str) -> None:
        path = urlsplit(self.path).path
        if not self.same_origin():
            self.error_json(403, "Origin verification failed.")
            return
        data = self.read_json()
        if data is None:
            return
        with database() as db:
            if method == 'POST' and path == '/api/reporting/submit':
                try:
                    reporting.submit(self, db, data)
                except (ValueError, TypeError) as error:
                    self.error_json(400, str(error))
                return
            if method == 'POST' and path.startswith('/api/public/red-tags/'):
                redtag_public.post(self, db, path, data)
                return
            if method == "POST" and path == "/api/login":
                self.login(db, data)
                return
            session = self.authorize(db, csrf=True)
            if not session:
                return
            user, details = session
            if method == 'POST' and path in (f'{flood_alerts.PUSH_PATH}/subscribe', f'{flood_alerts.PUSH_PATH}/unsubscribe'):
                flood_alerts.change_subscription(self, db, path, data, user)
                return
            flood_ack = flood_alerts.ACK_PATH.fullmatch(path)
            if method == 'POST' and flood_ack:
                flood_alerts.acknowledge(self, db, flood_ack[1], user)
                return
            if path.startswith('/api/finding-orders/'):
                finding_orders.handle(self, db, path, method, data, user, patrol_files())
                return
            if path.startswith('/api/she-monitoring/'):
                she_monitoring.change(self, db, path, method, data, user)
                return
            if path.startswith("/api/red-tags"):
                redtag.change(self, db, path, method, data, user)
                return
            if path.startswith(safety_calendar.PREFIX + '/'):
                safety_calendar.change(self, db, path, method, data, user)
                return
            if path.startswith('/api/reporting/'):
                reporting.change(self, db, path, method, data, user)
                return
            if method == 'POST' and re.fullmatch(r'/api/patrols/\d+/updates', path):
                self.create_patrol_update(db, int(path.split('/')[3]), data, user)
                return
            if path == '/api/patrol-templates' or re.fullmatch(r'/api/patrol-templates/\d+', path):
                self.save_patrol_template(db, path, method, data, user)
                return
            if method == 'POST' and re.fullmatch(r'/api/patrols/\d+/complete', path):
                self.complete_patrol(db, int(path.split('/')[3]), user)
                return
            if method == "POST" and path == "/api/patrols":
                self.create_patrol(db, data, user)
                return
            if path.startswith("/api/cmms/"):
                self.cmms_change(path, method, data, user)
                return
            if method == "POST" and path == "/api/logout":
                db.execute("DELETE FROM sessions WHERE token_hash=?", (details["token_hash"],))
                db.commit()
                self.send_json(200, {"ok": True}, {"Set-Cookie": self.cookie_header("", clear=True)})
                return
            if method == "POST" and path == "/api/me/password":
                self.change_password(db, user, data)
                return
            if user["role"] not in ("admin", "executive"):
                self.error_json(403, "Executive or Admin access required.")
                return
            if method == "POST" and path == "/api/users":
                if user["role"] == "executive" and data.get("role", "user") not in access.EXECUTIVE_MANAGED:
                    self.error_json(403, "Executives can create User and Red Tag PIC accounts only.")
                    return
                self.create_user(db, data)
                return
            match = re.fullmatch(r"/api/users/(\d+)", path)
            if method == "PATCH" and match:
                self.update_user(db, user, int(match.group(1)), data)
                return
            if method == "DELETE" and match:
                self.delete_user(db, user, int(match.group(1)))
                return
            match = re.fullmatch(r"/api/users/(\d+)/reset-password", path)
            if method == "POST" and match:
                target = db.execute("SELECT role FROM users WHERE id=?", (int(match.group(1)),)).fetchone()
                if user["role"] == "executive" and (not target or target["role"] not in access.EXECUTIVE_MANAGED):
                    self.error_json(403, "Executives can manage User and Red Tag PIC accounts only.")
                    return
                self.reset_password(db, user["id"], int(match.group(1)), data)
                return
            self.error_json(404, "Not found.")

    def save_patrol_template(self, db, path, method, data, user):
        title, description, questions = data.get('title'), data.get('description', ''), data.get('questions')
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 120 or not isinstance(description, str) or len(description) > 2000 or not isinstance(questions, list) or not 1 <= len(questions) <= 100:
            self.error_json(400, 'Add a title and 1–100 questions.')
            return
        clean, ids = [], set()
        for q in questions:
            if not isinstance(q, dict) or not isinstance(q.get('id'), str) or not re.fullmatch(r'q_[a-zA-Z0-9_]{1,50}', q['id']) or q['id'] in ids or q.get('type') not in ('status', 'text', 'choice', 'photo') or not isinstance(q.get('label'), str) or not 1 <= len(q['label'].strip()) <= 500 or type(q.get('required')) is not bool:
                self.error_json(400, 'Each question needs a unique ID, label, type, and required setting.')
                return
            options = q.get('options', [])
            if q['type'] == 'choice' and (not isinstance(options, list) or not 2 <= len(options) <= 30 or any(not isinstance(o, str) or not 1 <= len(o.strip()) <= 200 for o in options) or len(set(options)) != len(options)):
                self.error_json(400, 'Multiple choice questions need 2–30 unique options.')
                return
            ids.add(q['id'])
            clean.append(dict(id=q['id'], label=q['label'].strip(), type=q['type'], required=q['required'], options=options if q['type'] == 'choice' else []))
        if sum(q['type'] == 'photo' and q['required'] for q in clean) > 10:
            self.error_json(400, 'Use at most 10 required photo questions per checklist.')
            return
        definition = json.dumps(dict(title=title.strip(), description=description.strip(), questions=clean))
        if method == 'POST' and path == '/api/patrol-templates':
            cursor = db.execute('INSERT INTO patrol_templates(user_id,definition_json) VALUES(?,?)', (user['id'], definition))
            template_id = cursor.lastrowid
        elif method == 'PATCH' and re.fullmatch(r'/api/patrol-templates/\d+', path):
            if type(data.get('revision')) is not int:
                self.error_json(400, 'Provide the checklist revision.')
                return
            template_id = int(path.split('/')[-1])
            table = 'patrol_default_template' if template_id == 0 else 'patrol_templates'
            row = db.execute(f'SELECT * FROM {table} WHERE id=?', (template_id,)).fetchone()
            if not row or (user['role'] not in ('executive', 'admin') and (template_id == 0 or row['user_id'] != user['id'])):
                self.error_json(403, 'You can edit your own checklists. Executives and admins can edit all checklists.')
                return
            cursor = db.execute(f'UPDATE {table} SET definition_json=?,revision=revision+1 WHERE id=? AND revision=?', (definition, template_id, data.get('revision')))
            if cursor.rowcount != 1:
                self.error_json(409, 'Another device updated this checklist. Reload before editing.')
                return
        else:
            self.error_json(404, 'Not found.')
            return
        db.commit()
        self.send_json(200, {'id': template_id})

    def complete_patrol(self, db, patrol_id, user):
        row = db.execute("SELECT * FROM patrols WHERE id=? AND (user_id=? OR ? IN ('executive','admin'))", (patrol_id, user['id'], user['role'])).fetchone()
        if not row:
            self.error_json(404, 'Patrol not found.')
            return
        template = json.loads(row['template_json'])
        if template:
            for q in template['questions']:
                if q['type'] == 'photo' and q['required'] and not db.execute('SELECT 1 FROM patrol_attachments WHERE patrol_id=? AND question_id=?', (patrol_id, q['id'])).fetchone():
                    self.error_json(400, f"Upload a photo for: {q['label']}")
                    return
            missing = not_ok_without_photo(db, patrol_id, template, json.loads(row['answers_json']))
            if missing:
                self.error_json(400, f"Add a photo for every NOT OK item. Missing: {missing[0]}" + (f" (+{len(missing)-1} more)" if len(missing) > 1 else ''))
                return
        db.execute('UPDATE patrols SET completed=1 WHERE id=?', (patrol_id,))
        db.commit()
        self.send_json(200, {'ok': True})

    def create_patrol_update(self, db, patrol_id, data, user):
        db.execute('BEGIN IMMEDIATE')
        row = db.execute("SELECT * FROM patrols WHERE id=? AND completed=1 AND (user_id=? OR ? IN ('executive','admin'))", (patrol_id, user['id'], user['role'])).fetchone()
        if not row:
            self.error_json(404, 'Completed patrol not found.')
            return
        default = db.execute('SELECT definition_json FROM patrol_default_template WHERE id=0').fetchone()
        issues = patrol_cards.finding_items(row, json.loads(default['definition_json']) if default else {'questions': []})
        states = patrol_cards.item_states(db, row, issues)
        # item_key names one NOT OK item; empty means the update covers the whole patrol.
        item_key = data.get('item_key', '')
        if not isinstance(item_key, str) or (item_key and item_key not in states):
            self.error_json(400, 'Choose a NOT OK item on this patrol.')
            return
        current = states[item_key]['status'] if item_key else patrol_cards.overall_status(states)
        message, status = data.get('message', ''), data.get('status', current)
        if not isinstance(message, str) or not 1 <= len(message.strip()) <= 2000 or status not in ('open', 'action_taken', 'resolved'):
            self.error_json(400, 'Add a message of up to 2,000 characters and choose a valid status.')
            return
        if status == 'resolved' and current != 'resolved' and user['role'] not in ('executive', 'admin'):
            self.error_json(403, 'An Executive or Admin must verify and close the finding.')
            return
        if data.get('expected_status') != current:
            self.error_json(409, 'This finding changed. Review the latest update and send again.')
            return
        now = int(time.time())
        cursor = db.execute('INSERT INTO patrol_updates(patrol_id,user_id,message,status,created_at,item_key) VALUES(?,?,?,?,?,?)', (patrol_id, user['id'], message.strip(), status, now, item_key))
        for key in (states if not item_key else [item_key]):
            states[key]['status'] = status
        db.execute('UPDATE patrols SET followup_status=? WHERE id=?', (patrol_cards.overall_status(states), patrol_id))
        db.commit()
        self.send_json(201, {'id': cursor.lastrowid})

    def patrol_summary(self, db: sqlite3.Connection, user: sqlite3.Row) -> None:
        today = datetime.now(timezone(timedelta(hours=8))).replace(hour=0, minute=0, second=0, microsecond=0)
        day_start, day_end = int(today.timestamp()), int((today + timedelta(days=1)).timestamp())
        month_start = int(today.replace(day=1).timestamp())
        week_start = int((today - timedelta(days=6)).timestamp())
        team = user['role'] in ('admin', 'executive')
        owner, params = ('', ()) if team else (' AND user_id=?', (user['id'],))
        counts = dict(db.execute('''SELECT
            COALESCE(SUM(created_at>=? AND created_at<?),0) AS today,
            COALESCE(SUM(created_at>=? AND created_at<?),0) AS month,
            COALESCE(SUM(followup_status='open'),0) AS open,
            COALESCE(SUM(followup_status='action_taken'),0) AS awaiting_review
            FROM patrols WHERE completed=1''' + owner,
            (day_start, day_end, month_start, day_end, *params)).fetchone())
        days = {r['bucket']: r['count'] for r in db.execute('''SELECT CAST((created_at-?)/86400 AS INTEGER) AS bucket,COUNT(*) AS count
            FROM patrols WHERE completed=1 AND created_at>=? AND created_at<?''' + owner + ' GROUP BY bucket',
            (week_start, week_start, day_end, *params))}
        default = db.execute('SELECT definition_json FROM patrol_default_template WHERE id=0').fetchone()
        default_template = json.loads(default['definition_json']) if default else {'questions':[]}
        recent = [patrol_cards.card(db,row,default_template) for row in db.execute('SELECT * FROM patrols WHERE completed=1' + owner + ' ORDER BY created_at DESC,id DESC LIMIT 5',params)]
        attention=[]
        attention_total=0
        counts['open']=0
        # Awaiting review counts NOT OK items waiting for SHE to verify, matching the tracker list.
        awaiting_items,counted_items=0,False
        for row in db.execute("SELECT * FROM patrols WHERE completed=1 AND followup_status!='resolved'" + owner + ' ORDER BY created_at,id',params):
            item=patrol_cards.card(db,row,default_template,photo=False)
            if item['progress']:
                counted_items=True
                awaiting_items+=item['progress']['action_taken']
            if not item['needs_attention']:
                continue
            attention_total+=1
            if item['status']=='open':counts['open']+=1
            if len(attention)<50:
                item['thumbnail_url']=patrol_cards.first_photo(db,row['id'])
                attention.append(item)
        if counted_items:
            counts['awaiting_review']=awaiting_items
        overview_rows = recent + attention
        after_photos = {patrol_id: patrol_cards.latest_followup_photo(db, patrol_id)
                        for patrol_id in {item['id'] for item in overview_rows}}
        for item in overview_rows:
            item['after_url'] = after_photos[item['id']]
        self.send_json(200, dict(scope='team' if team else 'mine', date=today.date().isoformat(), counts=counts, recent=recent,
                                 attention=attention,attention_total=attention_total,
                                 week=[dict(date=(today-timedelta(days=6-i)).date().isoformat(), count=days.get(i,0)) for i in range(7)]))

    def patrol_findings(self, db: sqlite3.Connection, user: sqlite3.Row) -> None:
        """NOT OK items for follow-up: ?start=&end= for a calendar range (with patrols per day),
        or ?open=1 for every item not yet closed, across all dates."""
        query = parse_qs(urlsplit(self.path).query)
        conditions, args = ['completed=1'], []
        if user['role'] not in ('admin', 'executive'):
            conditions.append('user_id=?'); args.append(user['id'])
        unresolved = query.get('open') == ['1']
        if unresolved:
            conditions.append("followup_status!='resolved'")
        else:
            try:
                start, end = int(query['start'][0]), int(query['end'][0])
                if not 0 <= start < end <= 4_102_444_800 or end - start > 45 * 86_400:
                    raise ValueError
            except (KeyError, ValueError, IndexError):
                self.error_json(400, 'Choose a valid calendar month.')
                return
            conditions.append('created_at>=? AND created_at<?'); args.extend((start, end))
        default = db.execute('SELECT definition_json FROM patrol_default_template WHERE id=0').fetchone()
        default_template = json.loads(default['definition_json']) if default else {'questions': []}
        malaysia = timezone(timedelta(hours=8))
        items, days = [], {}
        for row in db.execute('SELECT * FROM patrols WHERE ' + ' AND '.join(conditions) + ' ORDER BY created_at DESC,id DESC', args):
            day = datetime.fromtimestamp(row['created_at'], malaysia).date().isoformat()
            days[day] = days.get(day, 0) + 1
            rows = patrol_cards.findings(db, row, default_template)
            items.extend(item for item in rows if not unresolved or item['status'] != 'resolved')
            if len(items) >= 500:
                break
        self.send_json(200, {'findings': items[:500], 'patrols_by_day': {} if unresolved else days})

    def patrol_get(self, db: sqlite3.Connection, path: str, user: sqlite3.Row) -> None:
        if path == "/api/patrols":
            query = parse_qs(urlsplit(self.path).query)
            owner_clause = " AND p.user_id=?" if user["role"] not in ("admin", "executive") else ""
            owner_params = (user["id"],) if owner_clause else ()
            paged=query.get('history')==['1']
            next_cursor=None
            conditions=['p.completed=1']
            args=[]
            if owner_clause:
                conditions.append('p.user_id=?');args.extend(owner_params)
            if "start" in query or "end" in query:
                try:
                    start,end=int(query['start'][0]),int(query['end'][0])
                    if not 0<=start<end<=4_102_444_800 or end-start>32*86_400:raise ValueError
                except (KeyError,ValueError,IndexError):
                    self.error_json(400,'Choose a valid week or month.');return
                conditions.append('p.created_at>=? AND p.created_at<?');args.extend((start,end))
            if paged:
                try:
                    size=int(query.get('limit',['50'])[0])
                    if not 1<=size<=100:raise ValueError
                    if query.get('cursor'):
                        stamp,identifier=map(int,query['cursor'][0].split(':'))
                        if not 0<=stamp<=4_102_444_800 or identifier<1:raise ValueError
                        conditions.append('(p.created_at<? OR (p.created_at=? AND p.id<?))');args.extend((stamp,stamp,identifier))
                except (ValueError,IndexError):
                    self.error_json(400,'Invalid patrol history page.');return
            limit=' LIMIT ?' if paged else (' LIMIT 100' if 'start' not in query else '')
            rows=db.execute('SELECT p.*,u.display_name AS submitted_by FROM patrols p JOIN users u ON u.id=p.user_id WHERE '+
                            ' AND '.join(conditions)+' ORDER BY p.created_at DESC,p.id DESC'+limit,(*args,size+1) if paged else args).fetchall()
            if paged and len(rows)>size:
                rows=rows[:size]
                next_cursor=f"{rows[-1]['created_at']}:{rows[-1]['id']}"
            default=db.execute('SELECT definition_json FROM patrol_default_template WHERE id=0').fetchone()
            default_template=json.loads(default['definition_json']) if default else {'questions':[]}
            patrols = []
            for row in rows:
                card=patrol_cards.card(db,row,default_template)
                answers = json.loads(row["answers_json"])
                template = json.loads(row['template_json'])
                status_answers = [answers.get(q['id']) for q in template['questions'] if q['type'] == 'status'] if template else list(answers.values())
                counts = {status: sum(value == status for value in status_answers) for status in PATROL_STATUSES}
                sections = {group: sum(answers.get(f"{group}_{index}", answers.get(f"q_{group}_{index}")) == "not_ok" for index in range(size))
                            for group, size in PATROL_GROUPS.items()}
                patrols.append({"id": row["id"], "inspector_name": row["inspector_name"], "rating": row["rating"],
                                "created_at": row["created_at"], "submitted_by": row["submitted_by"],
                                "counts": counts, "not_ok_by_section": sections,
                                'title': template['title'] if template else 'Daily Safety Patrol Checklist',
                                'remarks': row['remarks'],
                                'followup_status': row['followup_status'],
                                'update_count':card['update_count'],'progress':card['progress'],'thumbnail_url':card['thumbnail_url'],'issues':card['issues'],'needs_attention':card['needs_attention'],
                                'attachments': [dict(a) for a in db.execute('SELECT id,filename,mime_type,size,question_id FROM patrol_attachments WHERE patrol_id=? AND update_id IS NULL ORDER BY created_at,id', (row['id'],))],
                                'after_photos': [dict(a) for a in db.execute("SELECT id,filename,mime_type,size FROM patrol_attachments WHERE patrol_id=? AND update_id IS NOT NULL AND mime_type IN ('image/jpeg','image/png','image/gif','image/webp') ORDER BY created_at,id", (row['id'],))]})
            self.send_json(200, {"patrols": patrols,"next_cursor":next_cursor})
            return
        match = re.fullmatch(r"/api/patrols/(\d+)(?:/attachments/([0-9a-f]{32}))?", path)
        patrol_id, attachment_id = int(match.group(1)), match.group(2)
        row = db.execute("SELECT p.*,u.display_name AS submitted_by FROM patrols p JOIN users u ON u.id=p.user_id "
                         "WHERE p.id=? AND (p.user_id=? OR ? IN ('executive','admin'))",
                         (patrol_id, user["id"], user["role"])).fetchone()
        if not row:
            self.error_json(404, "Patrol not found.")
            return
        if attachment_id:
            attachment = db.execute("SELECT * FROM patrol_attachments WHERE id=? AND patrol_id=?", (attachment_id, patrol_id)).fetchone()
            file = patrol_files() / attachment_id
            if not attachment or not file.is_file():
                self.error_json(404, "Attachment not found.")
                return
            self.send_response(200)
            self.send_header("Content-Type", attachment["mime_type"])
            disposition = 'inline' if attachment['mime_type'] in {'image/jpeg', 'image/png', 'image/gif', 'image/webp'} else 'attachment'
            self.send_header("Content-Disposition", f"{disposition}; filename*=UTF-8''{quote(attachment['filename'])}")
            self.send_header("Content-Length", str(attachment["size"]))
            self.send_header("Cache-Control", "no-store")
            self.security_headers()
            self.end_headers()
            with file.open("rb") as source:
                while chunk := source.read(1024 * 1024):
                    self.wfile.write(chunk)
            return
        attachments = db.execute("SELECT id,filename,mime_type,size,created_at,question_id FROM patrol_attachments WHERE patrol_id=? AND update_id IS NULL ORDER BY created_at,id", (patrol_id,)).fetchall()
        updates = []
        for update in db.execute('SELECT p.*,u.display_name AS author,u.role AS role FROM patrol_updates p JOIN users u ON u.id=p.user_id WHERE patrol_id=? ORDER BY created_at,id', (patrol_id,)):
            updates.append({**dict(update), 'attachments': [dict(a) for a in db.execute('SELECT id,filename,mime_type,size FROM patrol_attachments WHERE patrol_id=? AND update_id=? ORDER BY created_at,id', (patrol_id, update['id']))]})
        default=db.execute('SELECT definition_json FROM patrol_default_template WHERE id=0').fetchone()
        issues=patrol_cards.finding_items(row,json.loads(default['definition_json']) if default else {'questions':[]})
        states=patrol_cards.item_states(db,row,issues)
        items=[]
        for issue in issues:
            before,after=patrol_cards.item_photos(db,patrol_id,issue['key'])
            items.append({**issue,'status':states[issue['key']]['status'],'update_count':states[issue['key']]['updates'],'before':before,'after':after})
        self.send_json(200, {"patrol": {'items':items,'progress':patrol_cards.progress(states) if issues else None,"id": row["id"], "inspector_name": row["inspector_name"],
                                      "answers": json.loads(row["answers_json"]), "rating": row["rating"],
                                      'item_remarks': json.loads(row['item_remarks_json']),
                                      "remarks": row["remarks"], "created_at": row["created_at"],
                                      "submitted_by": row["submitted_by"], 'entered_at': row['entered_at'],
                                      'template': json.loads(row['template_json']), 'completed': bool(row['completed']),
                                      'followup_status': row['followup_status'], 'updates': updates,'issues':issues,
                                      "attachments": [dict(item) for item in attachments]}})

    def create_patrol(self, db: sqlite3.Connection, data: dict, user: sqlite3.Row) -> None:
        name = data.get("inspector_name")
        if name not in ("Sara", "Aman"):
            if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
                self.error_json(400, "Choose an inspector or enter their name.")
                return
            name = name.strip()
        answers = data.get("answers")
        template = None
        if data.get('template_id') is not None:
            if type(data['template_id']) is not int:
                self.error_json(400, 'Choose a valid checklist.')
                return
            table = 'patrol_default_template' if data['template_id'] == 0 else 'patrol_templates'
            row = db.execute(f'SELECT * FROM {table} WHERE id=?', (data['template_id'],)).fetchone()
            if not row:
                self.error_json(404, 'Checklist not found.')
                return
            if data.get('template_revision') != row['revision']:
                self.error_json(409, 'This checklist changed. Reload the form before submitting.')
                return
            template = json.loads(row['definition_json'])
            expected = {q['id'] for q in template['questions'] if q['type'] != 'photo'}
            if not isinstance(answers, dict) or set(answers) != expected:
                self.error_json(400, 'Answer the checklist questions.')
                return
            for question in template['questions']:
                if question['type'] == 'photo':
                    continue
                value = answers[question['id']]
                valid = isinstance(value, str) and len(value) <= 5000
                if question['required'] and not value:
                    valid = False
                if value and question['type'] == 'status' and value not in PATROL_STATUSES:
                    valid = False
                if value and question['type'] == 'choice' and value not in question['options']:
                    valid = False
                if not valid:
                    self.error_json(400, f"Invalid answer: {question['label']}")
                    return
        if template is None and db.execute('SELECT revision FROM patrol_default_template WHERE id=0').fetchone()['revision'] > 1:
            self.error_json(409, 'The default checklist changed. Reload the form before submitting.')
            return
        expected = {f"{group}_{index}" for group, count in PATROL_GROUPS.items() for index in range(count)}
        if template is None and (not isinstance(answers, dict) or set(answers) != expected or any(not isinstance(value, str) or value not in PATROL_STATUSES for value in answers.values())):
            self.error_json(400, "Answer every checklist item with OK, NOT OK, or N/A.")
            return
        rating = data.get("rating")
        item_remarks = data.get('item_remarks', {})
        remark_keys = {q['id'] for q in template['questions']} if template else expected
        if not isinstance(item_remarks, dict) or not set(item_remarks).issubset(remark_keys) or any(not isinstance(value, str) or len(value) > 2000 for value in item_remarks.values()):
            self.error_json(400, 'Keep each item remark below 2,000 characters and use valid checklist items.')
            return
        item_remarks = {key: value.strip() for key, value in item_remarks.items() if value.strip()}
        remarks = data.get("remarks", "")
        if type(rating) is not int or rating not in (1, 2, 3) or not isinstance(remarks, str) or len(remarks) > 5000:
            self.error_json(400, "Choose a 1–3 star rating and keep remarks below 5,000 characters.")
            return
        now = int(time.time())
        try:
            created_at = patrol_date(data.get('patrol_date'), user, now)
        except ValueError as error:
            self.error_json(400, str(error))
            return
        cursor = db.execute("INSERT INTO patrols(user_id,inspector_name,answers_json,rating,remarks,created_at,template_json,completed,item_remarks_json,entered_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                            (user["id"], name, json.dumps(answers, separators=(",", ":")), rating, remarks.strip(), created_at, json.dumps(template), 0 if template else 1, json.dumps(item_remarks), now if created_at != now else None))
        db.commit()
        self.send_json(201, {"id": cursor.lastrowid})

    def patrol_upload(self, db: sqlite3.Connection, path: str, user: sqlite3.Row) -> None:
        patrol_id = int(re.fullmatch(r"/api/patrols/(\d+)/attachments", path).group(1))
        patrol = db.execute("SELECT * FROM patrols WHERE id=? AND (user_id=? OR ? IN ('executive','admin'))", (patrol_id, user['id'], user['role'])).fetchone()
        if not patrol:
            self.error_json(404, "Patrol not found.")
            return
        update_id = self.headers.get('X-Update-Id', '')
        if update_id:
            if not update_id.isdecimal() or not db.execute('SELECT 1 FROM patrol_updates WHERE id=? AND patrol_id=? AND user_id=?', (update_id, patrol_id, user['id'])).fetchone():
                self.error_json(400, 'Choose your own follow-up on this patrol.')
                return
            update_id = int(update_id)
        else:
            update_id = None
        count = db.execute("SELECT COUNT(*) FROM patrol_attachments WHERE patrol_id=? AND update_id IS ?", (patrol_id, update_id)).fetchone()[0]
        if count >= attachment_limit(update_id):
            self.error_json(400, "Use up to 10 attachments per patrol or follow-up.")
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        if not 1 <= size <= MAX_PATROL_FILE:
            self.error_json(400, "Each attachment must be 1 GB or smaller.")
            return
        name = self.headers.get("X-File-Name", "")
        try:
            from urllib.parse import unquote
            name = unquote(name)
        except ValueError:
            name = ""
        name = Path(name.replace("\\", "/")).name
        if not 1 <= len(name) <= 180 or Path(name).suffix.lower() not in PATROL_EXTENSIONS:
            self.error_json(400, "Use a Word, Excel, PowerPoint, PDF, image, video, or audio file.")
            return
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        if update_id and Path(name).suffix.lower() not in {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.heic'}:
            self.error_json(400, 'Choose photos for the follow-up.')
            return
        question_id = self.headers.get('X-Question-Id', '')
        if update_id and question_id:
            self.error_json(400, 'Follow-up photos belong to the update, not the original checklist.')
            return
        if question_id:
            template = json.loads(patrol['template_json'])
            # Photo questions, and OK / NOT OK items (proof for a NOT OK answer), take item photos.
            question = next((q for q in template['questions'] if q['id'] == question_id and q['type'] in ('photo', 'status')), None) if template else None
            if not question or Path(name).suffix.lower() not in {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.heic'}:
                self.error_json(400, 'Choose a photo for a valid photo question.')
                return
        attachment_id = uuid.uuid4().hex
        patrol_files().mkdir(parents=True, exist_ok=True)
        target = patrol_files() / attachment_id
        remaining = size
        try:
            with target.open("xb") as output:
                while remaining:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise ConnectionError("Incomplete upload")
                    output.write(chunk)
                    remaining -= len(chunk)
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT COUNT(*) FROM patrol_attachments WHERE patrol_id=? AND update_id IS ?', (patrol_id, update_id)).fetchone()[0] >= attachment_limit(update_id):
                target.unlink(missing_ok=True)
                self.error_json(400, 'A patrol can have up to 10 attachments.')
                return
            db.execute("INSERT INTO patrol_attachments(id,patrol_id,filename,mime_type,size,created_at,question_id,update_id) VALUES(?,?,?,?,?,?,?,?)",
                       (attachment_id, patrol_id, name, mime, size, int(time.time()), question_id, update_id))
            db.commit()
        except Exception:
            target.unlink(missing_ok=True)
            raise
        self.send_json(201, {"id": attachment_id, "filename": name, "size": size})

    def cmms_change(self, path: str, method: str, data: dict, user: sqlite3.Row) -> None:
        plant = str(data.get("plant", "port-klang"))
        try:
            actor = bridge.identity()
            if method == "POST" and path == "/api/cmms/work-orders":
                description = str(data.get("issueDescription", "")).strip()
                if not 5 <= len(description) <= 5000:
                    raise CmmsError(400, "Describe the issue in at least 5 characters.")
                category = str(data.get("issueCategoryName", "Other")).strip()[:100]
                machine = str(data.get("machineName", "Others")).strip()[:100]
                payload = {
                    "requesterId": actor["id"], "type": str(data.get("type", "maintenance")),
                    "priority": str(data.get("priority", "medium")),
                    "responsibleDepartment": "SHE", "reportedByDepartment": "SHE",
                    "reportedByName": user["display_name"], "issueDescription": description,
                    "title": f"{machine} - {category}", "machineName": machine,
                    "area": str(data.get("area", "General")).strip()[:100],
                    "location": str(data.get("location", "General")).strip()[:100],
                    "issueCategoryName": category,
                }
                if payload["type"] not in ("office", "maintenance", "project", "kaizen") or payload["priority"] not in ("low", "medium", "high", "critical"):
                    raise CmmsError(400, "Invalid work order type or priority.")
                for key in ("sectionId", "machineId", "issueCategoryId"):
                    if data.get(key):
                        payload[key] = str(data[key])
                result = bridge.call("/api/work-orders", "POST", payload, plant)
                self.send_json(201, result)
                return
            order = re.fullmatch(r"/api/cmms/work-orders/([a-zA-Z0-9-]+)/(verification|comments|attachments)", path)
            if order:
                order_id, action = order.groups()
                current = bridge.she_order(order_id, plant)
                endpoint = f"/api/work-orders/{quote(order_id)}"
                if method == "PATCH" and action == "verification":
                    if current["status"] != "resolved" or data.get("status") not in ("closed", "returned"):
                        raise CmmsError(400, "Only resolved jobs can be closed or returned.")
                    note = str(data.get("note", "")).strip()
                    if data["status"] == "returned" and len(note) < 5:
                        raise CmmsError(400, "Explain why the job is being returned.")
                    payload = {"actorId": actor["id"], "status": data["status"], "note": f"{user['display_name']} (SHE Digital): {note}".strip()}
                    result = bridge.call(endpoint + "/status", "PATCH", payload, plant)
                    if data["status"] == "closed":
                        with database() as db:
                            reporting.close_verified_sources(db, order_id, plant, current.get("number", ""), user)
                    self.send_json(200, result)
                    return
                if method == "POST" and action == "comments":
                    note = str(data.get("message", "")).strip()
                    if not 1 <= len(note) <= 2000:
                        raise CmmsError(400, "Enter a note of up to 2,000 characters.")
                    self.send_json(201, bridge.call(endpoint + "/comments", "POST", {"actorId": actor["id"], "message": f"{user['display_name']} (SHE Digital): {note}"}, plant))
                    return
                if method == "POST" and action == "attachments":
                    if data.get("kind") not in ("issue", "return_evidence"):
                        raise CmmsError(400, "Invalid photo type.")
                    try:
                        content = base64.b64decode(str(data.get("content", "")), validate=True)
                    except (ValueError, binascii.Error) as error:
                        raise CmmsError(400, "Invalid photo.") from error
                    mime = str(data.get("mimeType", ""))
                    if mime not in ("image/jpeg", "image/png", "image/webp") or not 1 <= len(content) <= 5_000_000:
                        raise CmmsError(400, "Use a JPEG, PNG, or WebP photo smaller than 5 MB.")
                    name = str(data.get("filename", "photo"))
                    self.send_json(201, bridge.upload_photo(order_id, plant, name, mime, content, actor["id"], data["kind"]))
                    return
            if method == "POST" and path == "/api/cmms/push/subscriptions":
                subscription = data.get("subscription")
                if not isinstance(subscription, dict):
                    raise CmmsError(400, "Invalid push subscription.")
                self.send_json(201, bridge.call("/api/push/subscriptions", "POST", subscription, plant))
                return
            self.error_json(404, "Not found.")
        except CmmsError as error:
            self.error_json(error.status, str(error))

    def login(self, db: sqlite3.Connection, data: dict) -> None:
        username = str(data.get("username", "")).strip().lower()
        password = data.get("password", "")
        if not USERNAME_RE.fullmatch(username) or not isinstance(password, str) or len(password) > 128:
            self.error_json(401, "Invalid username or password.")
            return
        key = (self.client_address[0], username)
        now = time.time()
        with LOGIN_LOCK:
            attempts = [stamp for stamp in FAILED_LOGINS.get(key, []) if stamp > now - 900]
            FAILED_LOGINS[key] = attempts
            if len(attempts) >= 5:
                self.error_json(429, "Too many attempts. Try again in 15 minutes.")
                return
        user = db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if not user or not user["active"] or not verify_password(password, user["password_hash"]):
            with LOGIN_LOCK:
                FAILED_LOGINS.setdefault(key, []).append(now)
            self.error_json(401, "Invalid username or password.")
            return
        with LOGIN_LOCK:
            FAILED_LOGINS.pop(key, None)
        token = secrets.token_hex(32)
        csrf = secrets.token_hex(32)
        db.execute("DELETE FROM sessions WHERE expires_at<=?", (int(now),))
        db.execute("INSERT INTO sessions(token_hash,user_id,csrf_token,expires_at,created_at) VALUES(?,?,?,?,?)", (hashlib.sha256(token.encode()).hexdigest(), user["id"], csrf, int(now) + SESSION_SECONDS, int(now)))
        db.commit()
        self.send_json(200, {"user": public_user(user), "csrf_token": csrf}, {"Set-Cookie": self.cookie_header(token)})

    def create_user(self, db: sqlite3.Connection, data: dict) -> None:
        username = str(data.get("username", "")).strip().lower()
        name = str(data.get("display_name", "")).strip()
        role = data.get("role", "user")
        password = data.get("password")
        if not USERNAME_RE.fullmatch(username) or not 1 <= len(name) <= 80 or role not in access.ROLES or not valid_password(password):
            self.error_json(400, "Enter a valid username, display name, role and password of at least 12 characters.")
            return
        try:
            feature_access = access.validate(data["features"]) if "features" in data else None
        except ValueError as error:
            self.error_json(400, str(error))
            return
        if "pic_links" in data and role != access.PIC_ROLE:
            self.error_json(400, "Only Red Tag PIC accounts have PIC names.")
            return
        try:
            cursor = db.execute("INSERT INTO users(username,display_name,password_hash,role,active,created_at) VALUES(?,?,?,?,1,?)", (username, name, hash_password(password), role, int(time.time())))
        except sqlite3.IntegrityError:
            self.error_json(409, "That username is already in use.")
            return
        db.execute("UPDATE users SET feature_access=? WHERE id=?", (feature_access, cursor.lastrowid))
        if not self.link_pic(db, cursor.lastrowid, data):
            return
        created = db.execute("SELECT * FROM users WHERE id=?", (cursor.lastrowid,)).fetchone()
        db.commit()
        self.send_json(201, {"user": public_user(created)})

    def link_pic(self, db: sqlite3.Connection, user_id: int, data: dict) -> bool:
        """Save the PIC names chosen for an account. On a problem, undo the whole account change and say why."""
        if "pic_links" not in data:
            return True
        try:
            redtag.link_account(db, user_id, data["pic_links"])
            return True
        except ValueError as error:
            db.rollback()
            self.error_json(400, str(error))
            return False

    def update_user(self, db: sqlite3.Connection, actor: sqlite3.Row, user_id: int, data: dict) -> None:
        db.execute("BEGIN IMMEDIATE")
        target = db.execute("SELECT * FROM users WHERE id=? AND deleted_at IS NULL", (user_id,)).fetchone()
        if not target:
            self.error_json(404, "User not found.")
            return
        if not data or set(data) - {"username", "display_name", "role", "active", "features", "pic_links"}:
            self.error_json(400, "Invalid update.")
            return
        name = str(data.get("display_name", target["display_name"])).strip()
        role = data.get("role", target["role"])
        active = data.get("active", bool(target["active"]))
        if not 1 <= len(name) <= 80 or role not in access.ROLES or not isinstance(active, bool):
            self.error_json(400, "Invalid user details.")
            return
        if actor["role"] == "executive" and not {target["role"], role} <= set(access.EXECUTIVE_MANAGED):
            self.error_json(403, "Executives can manage User and Red Tag PIC accounts only.")
            return
        if "pic_links" in data and role != access.PIC_ROLE:
            self.error_json(400, "Only Red Tag PIC accounts have PIC names.")
            return
        try:
            feature_access = access.validate(data["features"]) if "features" in data else target["feature_access"]
        except ValueError as error:
            self.error_json(400, str(error))
            return
        if user_id == actor["id"] and (role != "admin" or not active):
            self.error_json(400, "You cannot remove your own admin access.")
            return
        if target["role"] == "admin" and target["active"] and (role != "admin" or not active):
            count = db.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1").fetchone()[0]
            if count <= 1:
                self.error_json(400, "At least one active admin is required.")
                return
        if "username" in data:
            username = data["username"].strip().lower() if isinstance(data["username"], str) else ""
            if username != target["username"].lower():
                if not USERNAME_RE.fullmatch(username):
                    self.error_json(400, "Usernames need 3–32 letters, numbers, dots, dashes or underscores.")
                    return
                if db.execute("SELECT 1 FROM users WHERE username=? AND id!=?", (username, user_id)).fetchone():
                    self.error_json(409, "That username is already in use.")
                    return
                db.execute("UPDATE users SET username=? WHERE id=?", (username, user_id))
        db.execute("UPDATE users SET display_name=?,role=?,active=? WHERE id=?", (name, role, int(active), user_id))
        db.execute("UPDATE users SET feature_access=? WHERE id=?", (feature_access, user_id))
        if not self.link_pic(db, user_id, data):
            return
        if not active:
            db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
        updated = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        db.commit()
        self.send_json(200, {"user": public_user(updated)})

    def delete_user(self, db: sqlite3.Connection, actor: sqlite3.Row, user_id: int) -> None:
        """Remove an account for good. Its row stays, hidden, so past patrols, red tags and reports keep the person's name."""
        db.execute("BEGIN IMMEDIATE")
        target = db.execute("SELECT * FROM users WHERE id=? AND deleted_at IS NULL", (user_id,)).fetchone()
        if not target:
            self.error_json(404, "User not found.")
            return
        if actor["role"] == "executive" and target["role"] not in access.EXECUTIVE_MANAGED:
            self.error_json(403, "Executives can manage User and Red Tag PIC accounts only.")
            return
        if user_id == actor["id"]:  # so an active admin always remains
            self.error_json(400, "You cannot delete your own account.")
            return
        # "~" is not allowed in usernames, so the old one is free and the new one can never clash or sign in.
        db.execute("UPDATE users SET username=?,password_hash='',active=0,deleted_at=? WHERE id=?", (f"~deleted-{user_id}", int(time.time()), user_id))
        db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
        redtag.link_account(db, user_id, [])
        db.execute("UPDATE redtag_findings SET assigned_user_id=NULL,revision=revision+1 WHERE assigned_user_id=? AND status NOT IN ('Resolved','Closed')", (user_id,))
        db.execute("DELETE FROM calendar_event_people WHERE user_id=? AND event_id IN (SELECT id FROM calendar_events WHERE event_date>=?)",
                   (user_id, safety_calendar.today().isoformat()))
        db.commit()
        self.send_json(200, {"ok": True})

    def reset_password(self, db: sqlite3.Connection, actor_id: int, user_id: int, data: dict) -> None:
        password = data.get("password")
        if not valid_password(password):
            self.error_json(400, "Password must contain 12–128 characters.")
            return
        if not db.execute("SELECT 1 FROM users WHERE id=? AND deleted_at IS NULL", (user_id,)).fetchone():
            self.error_json(404, "User not found.")
            return
        db.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(password), user_id))
        db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
        db.commit()
        headers = {"Set-Cookie": self.cookie_header("", clear=True)} if actor_id == user_id else None
        self.send_json(200, {"ok": True}, headers)

    def change_password(self, db: sqlite3.Connection, user: sqlite3.Row, data: dict) -> None:
        current = data.get("current_password", "")
        replacement = data.get("new_password", "")
        if not isinstance(current, str) or not verify_password(current, user["password_hash"]):
            self.error_json(400, "Current password is incorrect.")
            return
        if not valid_password(replacement):
            self.error_json(400, "New password must contain 12–128 characters.")
            return
        db.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(replacement), user["id"]))
        db.execute("DELETE FROM sessions WHERE user_id=?", (user["id"],))
        db.commit()
        self.send_json(200, {"ok": True}, {"Set-Cookie": self.cookie_header("", clear=True)})


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "create-admin":
        create_first_admin()
        return
    init_db()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    photo_sync_stop = Event()
    photo_sync_worker = Thread(target=reporting.run_order_photo_sync, args=(database, photo_sync_stop),
                               name='she-order-photos', daemon=True)
    photo_sync_worker.start()
    if appsheet_redtag.configured():  # AppSheet Red Tag migration sync; off once the setting is removed
        Thread(target=appsheet_redtag.run_sync, args=(database, photo_sync_stop),
               name='she-appsheet-redtag', daemon=True).start()
    safety_calendar.start(database, photo_sync_stop)
    print(f"SHE Digital listening on port {PORT}", flush=True)
    try:
        server.serve_forever()
    finally:
        photo_sync_stop.set()
        server.server_close()
        photo_sync_worker.join(timeout=1)


if __name__ == "__main__":
    main()
