"""Send flood notifications to an explicitly configured Telegram chat."""

import json
import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener


LOG = logging.getLogger(__name__)
WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="flood-telegram")
MALAYSIA_TIME = timezone(timedelta(hours=8))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def destination(simulated):
    if simulated and os.environ.get("SHE_TELEGRAM_ALLOW_TEST_ALERTS") != "1":
        return
    token = os.environ.get("SHE_TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("SHE_TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token) or not re.fullmatch(r"-?[0-9]+", chat_id):
        LOG.warning("Flood Telegram settings are invalid.")
        return
    return token, int(chat_id)


def queue_alert(event_id, detected_at, simulated):
    target = destination(simulated)
    if target:
        WORKER.submit(send_alert, *target, event_id, detected_at, simulated)


def format_time(value):
    return datetime.fromisoformat(value).astimezone(MALAYSIA_TIME).strftime("%d %b %Y, %H:%M MYT")


def send_alert(token, chat_id, event_id, detected_at, simulated):
    lines = [
        "TEST ONLY · SHE Digital" if simulated else "SHE Digital · EMERGENCY ALERT",
        "Warning: Water level high",
        f"Detected: {format_time(detected_at)}",
        ("Simulated event. No siren command was sent." if simulated
         else "Stay clear of floodwater. If water is rising nearby, move to higher ground using a safe route. Follow your site’s emergency instructions."),
        "Please check the water level.",
    ]
    send_message(token, chat_id, f"flood alert {event_id}", lines)


def queue_water_level_normal(status_since, simulated):
    target = destination(simulated)
    if not target:
        return
    lines = [
        "TEST ONLY · SHE Digital" if simulated else "SHE Digital · Water level update",
        "Water level is below the alert threshold.",
        "The flood sensor has returned to normal.",
        f"Reported: {format_time(status_since)}",
    ]
    WORKER.submit(send_message, *target, "water level normal notice", lines)


def queue_health_notice(reading, online):
    target = destination(bool(reading["simulated"]))
    if not target:
        return
    flooded = reading["status"] == "flooded"
    if online:
        lines = ["Pi connection restored",
                 "Flood sensor still reports water." if flooded else "Latest sensor reading: dry."]
    elif flooded:
        lines = [
            "🚨 Flood alert · Pi connection lost",
            "The flood sensor was reporting water when the Pi stopped responding. "
            "A power outage or network disruption is possible. The current water level is unknown.",
            "Please check the water level from a safe place.",
        ]
    else:
        lines = [
            "⚠️ Flood monitoring · Pi connection lost",
            "The Pi stopped reporting. A power outage or network disruption is possible. "
            "The current water level is unknown.",
        ]
    if reading["simulated"]:
        lines.insert(0, "TEST ONLY · SHE Digital")
    lines.extend([f"Device: {reading['device_id']}", f"Last contact: {format_time(reading['last_seen'])}"])
    WORKER.submit(send_message, *target, "Pi health notice", lines)


def send_message(token, chat_id, reference, lines):
    request = Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=json.dumps({"chat_id": chat_id, "text": "\n".join(lines)}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with build_opener(NoRedirect).open(request, timeout=8) as response:
            result = json.load(response)
        if not isinstance(result, dict) or result.get("ok") is not True:
            LOG.warning("Telegram did not confirm %s.", reference)
        else:
            LOG.info("Telegram accepted %s.", reference)
    except HTTPError as error:
        status = error.code
        error.close()
        LOG.warning("Telegram rejected %s (HTTP %s).", reference, status)
    except (OSError, ValueError):
        # Request URLs contain the bot token. Do not log the exception or URL.
        LOG.warning("Telegram delivery failed for %s.", reference)
