"""Store Raspberry Pi flood detections and staff acknowledgements."""

import hmac
import logging
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from uuid import UUID

import reporting_alerts
import flood_telegram


ALERTS_PATH = "/api/flood-alerts"
STATUS_PATH = f"{ALERTS_PATH}/status"
NOTIFICATIONS_PATH = f"{ALERTS_PATH}/notifications"
PUSH_PATH = f"{ALERTS_PATH}/push"
ACK_PATH = re.compile(r"/api/flood-alerts/([0-9a-f-]{36})/acknowledge")
STATUS_TIMEOUT = timedelta(seconds=45)
HEALTH_CHECK_INTERVAL = 30
LOG = logging.getLogger(__name__)


def init_db(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS flood_alerts (
            event_id TEXT PRIMARY KEY NOT NULL,
            device_id TEXT NOT NULL,
            location TEXT NOT NULL DEFAULT '',
            detected_at TEXT NOT NULL,
            received_at TEXT NOT NULL,
            simulated INTEGER NOT NULL DEFAULT 0 CHECK (simulated IN (0, 1)),
            acknowledged_at TEXT,
            acknowledged_by TEXT
        );
        CREATE INDEX IF NOT EXISTS flood_alerts_recent
            ON flood_alerts(detected_at DESC, received_at DESC, event_id DESC);
        CREATE TABLE IF NOT EXISTS flood_sensor_status (
            device_id TEXT PRIMARY KEY NOT NULL,
            location TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('normal', 'flooded')),
            status_since TEXT NOT NULL,
            event_id TEXT,
            last_seen TEXT NOT NULL,
            simulated INTEGER NOT NULL DEFAULT 0 CHECK (simulated IN (0, 1)),
            relay_on INTEGER CHECK (relay_on IN (0, 1))
        );
        CREATE TABLE IF NOT EXISTS flood_device_health (
            device_id TEXT PRIMARY KEY REFERENCES flood_sensor_status(device_id) ON DELETE CASCADE,
            first_missed_at TEXT NOT NULL,
            offline INTEGER NOT NULL DEFAULT 0 CHECK (offline IN (0, 1))
        );
    """)
    if not any(row[1] == "simulated" for row in db.execute("PRAGMA table_info(flood_alerts)")):
        db.execute("ALTER TABLE flood_alerts ADD COLUMN simulated INTEGER NOT NULL DEFAULT 0 CHECK (simulated IN (0, 1))")
    if not any(row[1] == "simulated" for row in db.execute("PRAGMA table_info(flood_sensor_status)")):
        db.execute("ALTER TABLE flood_sensor_status ADD COLUMN simulated INTEGER NOT NULL DEFAULT 0 CHECK (simulated IN (0, 1))")
    if not any(row[1] == "relay_on" for row in db.execute("PRAGMA table_info(flood_sensor_status)")):
        db.execute("ALTER TABLE flood_sensor_status ADD COLUMN relay_on INTEGER CHECK (relay_on IN (0, 1))")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def check_device_health(db, checked_at):
    """Record connection transitions before sending a single notice per transition."""
    # Serialize the check with incoming heartbeats and any other preview process.
    db.execute("BEGIN IMMEDIATE")
    notices = []
    rows = db.execute("""
        SELECT sensor.*, health.first_missed_at, health.offline
        FROM flood_sensor_status AS sensor
        LEFT JOIN flood_device_health AS health USING (device_id)
    """).fetchall()
    for row in rows:
        last_seen = datetime.fromisoformat(row["last_seen"])
        first_missed = row["first_missed_at"]
        if checked_at - last_seen < STATUS_TIMEOUT:
            if first_missed:
                db.execute("DELETE FROM flood_device_health WHERE device_id=?", (row["device_id"],))
                if row["offline"]:
                    notices.append((dict(row), True))
        elif first_missed is None or (not row["offline"] and last_seen > datetime.fromisoformat(first_missed)):
            db.execute("""
                INSERT INTO flood_device_health (device_id, first_missed_at)
                VALUES (?, ?) ON CONFLICT(device_id) DO UPDATE SET first_missed_at=excluded.first_missed_at
            """, (row["device_id"], checked_at.isoformat()))
        elif not row["offline"] and checked_at - datetime.fromisoformat(first_missed) >= timedelta(seconds=HEALTH_CHECK_INTERVAL):
            db.execute("UPDATE flood_device_health SET offline=1 WHERE device_id=?", (row["device_id"],))
            notices.append((dict(row), False))
    db.commit()
    return notices


def run_health_checks(database, stop):
    while not stop.wait(HEALTH_CHECK_INTERVAL):
        try:
            with database() as db:
                notices = check_device_health(db, datetime.now(timezone.utc))
            for reading, online in notices:
                flood_telegram.queue_health_notice(reading, online)
        except sqlite3.Error:
            LOG.exception("Could not check flood device health.")


def authorize_device(handler):
    token = os.environ.get("SHE_FLOOD_ALERT_TOKEN", "").strip()
    if not token:
        handler.error_json(503, "Flood device intake is not configured.")
        return False
    presented = handler.headers.get("Authorization", "")
    if not hmac.compare_digest(presented.encode(), f"Bearer {token}".encode()):
        handler.error_json(401, "Invalid flood device token.")
        return False
    return True


def device_details(data):
    device_id = data.get("device_id")
    location = data.get("location", "")
    if not isinstance(device_id, str) or not 1 <= len(device_id.strip()) <= 128:
        raise ValueError
    if not isinstance(location, str) or len(location.strip()) > 128:
        raise ValueError
    device_id.encode("utf-8")
    location.encode("utf-8")
    return device_id.strip(), location.strip()


def utc_timestamp(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError
    timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if timestamp.utcoffset() is None:
        raise ValueError
    return timestamp.astimezone(timezone.utc).isoformat(timespec="microseconds")


def alert_id(value):
    if not isinstance(value, str) or len(value) != 36:
        raise ValueError
    return str(UUID(value))


def report_status(handler, db, data):
    status = data.get("status")
    relay_on = data.get("relay_on")
    try:
        if status not in ("normal", "flooded"):
            raise ValueError
        device_id, location = device_details(data)
        status_since = utc_timestamp(data.get("status_since"))
        event_id = alert_id(data.get("event_id")) if status == "flooded" else None
        simulated = data.get("simulated", False)
        if not isinstance(simulated, bool):
            raise ValueError
        if relay_on is not None and not isinstance(relay_on, bool):
            raise ValueError
    except (ValueError, OverflowError):
        handler.error_json(400, "Provide a device ID, sensor status, and a timestamp with a time zone. Flooded status also requires an event UUID.")
        return
    db.execute("BEGIN IMMEDIATE")
    previous = db.execute(
        "SELECT status, simulated FROM flood_sensor_status WHERE device_id=?", (device_id,)
    ).fetchone()
    db.execute("""
        INSERT INTO flood_sensor_status (device_id, location, status, status_since, event_id, last_seen, simulated, relay_on)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(device_id) DO UPDATE SET
            location=excluded.location, status=excluded.status, status_since=excluded.status_since,
            event_id=excluded.event_id, last_seen=excluded.last_seen,
            simulated=excluded.simulated, relay_on=excluded.relay_on
    """, (device_id, location, status, status_since, event_id, now(), simulated, relay_on))
    db.commit()
    if status == "normal" and previous and previous["status"] == "flooded" and previous["simulated"] == simulated:
        flood_telegram.queue_water_level_normal(status_since, simulated)
    handler.send_json(200, {"ok": True})


def receive(handler, db, data):
    try:
        if data.get("event_type") != "flood_detected":
            raise ValueError
        event_id = alert_id(data.get("event_id"))
        device_id, location = device_details(data)
        detected_at = utc_timestamp(data.get("detected_at"))
        simulated = data.get("simulated", False)
        if not isinstance(simulated, bool):
            raise ValueError
    except (ValueError, OverflowError):
        handler.error_json(400, "Provide a flood_detected event with a UUID, a device ID, and a timestamp with a time zone.")
        return

    alert = (device_id, location, detected_at, simulated)
    inserted = db.execute("""
        INSERT INTO flood_alerts (event_id, device_id, location, detected_at, simulated, received_at)
        VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(event_id) DO NOTHING
    """, (event_id, *alert, now())).rowcount
    if not inserted:
        existing = db.execute(
            "SELECT device_id, location, detected_at, simulated FROM flood_alerts WHERE event_id=?",
            (event_id,),
        ).fetchone()
        if tuple(existing) != alert:
            handler.error_json(409, "This event ID is already used by a different alert.")
            return
    db.commit()
    if inserted:
        flood_telegram.queue_alert(event_id, detected_at, simulated)
    if inserted and not simulated and reporting_alerts.webpush is not None:
        path = db.execute("PRAGMA database_list").fetchone()[2]
        if path:
            reporting_alerts.WORKERS.submit(send_phone_alert, path, event_id, location or device_id)
    handler.send_json(201 if inserted else 200, {"event_id": event_id})


def send_phone_alert(path, event_id, location):
    try:
        with closing(sqlite3.connect(path, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            reporting_alerts.send_push(db, {
                "title": "Flood detected",
                "body": f"{location} · Tap to view Flood Alert.",
                "tag": f"she-flood-{event_id}",
            }, flood=True)
    except Exception:
        logging.getLogger(__name__).exception("Flood phone alert dispatch failed for %s.", event_id)


def change_subscription(handler, db, path, data, user):
    try:
        if path.endswith("/subscribe"):
            reporting_alerts.save_subscription(handler, db, data, user, flood=True)
            return
        endpoint = data.get("endpoint")
        if not isinstance(endpoint, str):
            raise ValueError("Invalid subscription.")
        db.execute("DELETE FROM flood_push_subscriptions WHERE endpoint=? AND user_id=?",
                   (endpoint, user["id"]))
        db.commit()
        handler.send_json(200, {"ok": True})
    except ValueError as error:
        handler.error_json(400, str(error))


def list_alerts(handler, db):
    rows = db.execute("""
        SELECT * FROM flood_alerts
        ORDER BY detected_at DESC, received_at DESC, event_id DESC
        LIMIT 100
    """)
    alerts = [dict(row) for row in rows]
    cutoff = datetime.now(timezone.utc) - STATUS_TIMEOUT
    devices = [
        {**dict(row), "online": datetime.fromisoformat(row["last_seen"]) >= cutoff}
        for row in db.execute("SELECT * FROM flood_sensor_status ORDER BY device_id")
    ]
    handler.send_json(200, {"alerts": alerts, "devices": devices})


def list_notifications(handler, db):
    current = datetime.now(timezone.utc)
    recent = (current - timedelta(minutes=5)).isoformat(timespec="microseconds")
    online = (current - STATUS_TIMEOUT).isoformat(timespec="microseconds")
    rows = db.execute("""
        SELECT alert.event_id, alert.device_id, alert.location, alert.detected_at, alert.simulated
        FROM flood_alerts AS alert
        WHERE alert.acknowledged_at IS NULL
          AND (alert.received_at >= ? OR EXISTS (
              SELECT 1 FROM flood_sensor_status AS sensor
              WHERE sensor.device_id = alert.device_id AND sensor.event_id = alert.event_id
                AND sensor.status = 'flooded' AND sensor.last_seen >= ?
          ))
        ORDER BY alert.received_at DESC, alert.event_id DESC
        LIMIT 100
    """, (recent, online))
    handler.send_json(200, {"alerts": [dict(row) for row in rows]})


def acknowledge(handler, db, event_id, user):
    db.execute("""
        UPDATE flood_alerts SET acknowledged_at=?, acknowledged_by=?
        WHERE event_id=? AND acknowledged_at IS NULL
    """, (now(), user["display_name"], event_id))
    row = db.execute("SELECT * FROM flood_alerts WHERE event_id=?", (event_id,)).fetchone()
    if row is None:
        handler.error_json(404, "Flood alert not found.")
        return
    db.commit()
    handler.send_json(200, {"alert": dict(row)})
