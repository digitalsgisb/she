"""Port Klang flood workspace forecast sourced from MET Malaysia."""

import json
import logging
from datetime import datetime, timedelta, timezone
from threading import Lock
from time import monotonic
from urllib.request import Request, urlopen


PATH = "/api/flood-alerts/weather"
FORECAST_URL = "https://api.data.gov.my/weather/forecast/?filter=Tn066%40location__location_id&limit=7"
MALAYSIA_TIME = timezone(timedelta(hours=8), "MYT")
PERIODS = ("morning", "afternoon", "night")
CACHE_SECONDS = 900
RETRY_SECONDS = 60
LOG = logging.getLogger(__name__)


def condition(value):
    text = value.strip()
    normalized = text.casefold()
    if normalized.startswith("ribut petir"):
        label = "Isolated thunderstorms" if "satu dua" in normalized else (
            "Scattered thunderstorms" if "beberapa" in normalized else "Thunderstorms")
        kind = "storm"
    elif normalized.startswith("hujan"):
        label = "Heavy rain" if "lebat" in normalized else (
            "Isolated rain" if "satu dua" in normalized else (
                "Scattered rain" if "beberapa" in normalized else "Rain"))
        kind = "heavy-rain" if "lebat" in normalized else "rain"
    else:
        return {
            "tiada hujan": ("dry", "No rain forecast"),
            "cerah": ("sun", "Sunny"),
            "berjerebu": ("cloud", "Hazy"),
            "mendung": ("cloud", "Cloudy"),
            "berawan": ("cloud", "Cloudy"),
        }.get(normalized, ("cloud", text))

    if "kawasan pantai" in normalized:
        label += " over coastal areas"
    elif "kawasan pedalaman" in normalized:
        label += " over inland areas"
    return kind, label


def forecast_for(rows, local_time):
    date = local_time.date().isoformat()
    period = PERIODS[0 if local_time.hour < 12 else 1 if local_time.hour < 18 else 2]
    row = rows.get(date, {})
    value = row.get(f"{period}_forecast")
    if not isinstance(value, str) or not value.strip():
        return None
    kind, label = condition(value)
    later = None
    if kind in ("dry", "sun", "cloud"):
        for upcoming in PERIODS[PERIODS.index(period) + 1:]:
            value = row.get(f"{upcoming}_forecast")
            if isinstance(value, str) and condition(value)[0] in ("rain", "heavy-rain", "storm"):
                later = upcoming
                break
    return {"date": date, "period": period, "condition": kind, "label": label, "rain_later": later}


class ForecastCache:
    def __init__(self):
        self.lock = Lock()
        self.rows = {}
        self.refresh_after = 0
        self.stale = False

    def get(self):
        with self.lock:
            if monotonic() >= self.refresh_after:
                self.refresh()
            forecast = forecast_for(self.rows, datetime.now(MALAYSIA_TIME))
            if forecast:
                forecast["stale"] = self.stale
            return forecast

    def refresh(self):
        try:
            request = Request(FORECAST_URL, headers={"Accept": "application/json", "User-Agent": "SHE-Digital/1.0"})
            with urlopen(request, timeout=5) as response:
                rows = json.loads(response.read(128_000))
            if not isinstance(rows, list):
                raise ValueError("Expected a forecast list")
            dates = {}
            for row in rows:
                if isinstance(row, dict) and isinstance(row.get("date"), str):
                    location = row.get("location")
                    if isinstance(location, dict) and location.get("location_id") == "Tn066":
                        dates[row["date"]] = row
            today = datetime.now(MALAYSIA_TIME).date().isoformat()
            if today not in dates:
                raise ValueError("Port Klang forecast for today is unavailable")
        except (OSError, ValueError) as error:
            LOG.warning("Could not refresh Port Klang forecast: %s", error)
            self.refresh_after = monotonic() + RETRY_SECONDS
            self.stale = True
            return
        self.rows = dates
        self.refresh_after = monotonic() + CACHE_SECONDS
        self.stale = False


cache = ForecastCache()
