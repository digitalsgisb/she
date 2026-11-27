"""Send one labeled flood event via the laptop preview database and Telegram bot."""

import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from secrets import token_urlsafe
from tempfile import gettempdir
from threading import Thread
from urllib.request import Request, urlopen
from uuid import uuid4


def main():
    if not os.environ.get("SHE_TELEGRAM_BOT_TOKEN", "").strip():
        raise SystemExit("Set SHE_TELEGRAM_BOT_TOKEN before running this test.")
    if not os.environ.get("SHE_TELEGRAM_CHAT_ID", "").strip():
        raise SystemExit("Set SHE_TELEGRAM_CHAT_ID before running this test.")

    database = Path(gettempdir()) / "she-interface-preview.db"
    if not database.is_file():
        raise SystemExit("The laptop preview database was not found.")
    os.environ["SAFETY_DB_PATH"] = str(database)
    os.environ["SHE_TELEGRAM_ALLOW_TEST_ALERTS"] = "1"
    device_token = token_urlsafe(32)
    os.environ["SHE_FLOOD_ALERT_TOKEN"] = device_token

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    import server

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    server.init_db()
    with server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as preview:
        worker = Thread(target=preview.serve_forever, daemon=True)
        worker.start()
        try:
            event = {
                "event_id": str(uuid4()),
                "device_id": "telegram-preview-test",
                "event_type": "flood_detected",
                "detected_at": datetime.now(timezone.utc).isoformat(),
                "simulated": True,
            }
            url = f"http://127.0.0.1:{preview.server_port}/api/flood-alerts"
            request = Request(
                url, json.dumps(event).encode("utf-8"),
                {"Content-Type": "application/json", "Authorization": f"Bearer {device_token}"},
                method="POST",
            )
            with urlopen(request, timeout=5) as response:
                print("The laptop preview accepted the test event.", flush=True)
            server.flood_alerts.flood_telegram.WORKER.shutdown(wait=True)
        finally:
            preview.shutdown()
            worker.join()


if __name__ == "__main__":
    main()
