#!/usr/bin/env python3
"""One-shot active BLE survey: scan once, record a summary row, exit.

Run periodically from a systemd timer (or cron) instead of a long-lived scan
loop. Each run is a fresh process, so BlueZ/D-Bus state is fully torn down at
exit — that teardown acts as a de-facto adapter reset between samples and keeps
active-scan start/stop churn from wedging the adapter across samples. A single
wedged run just records 0 devices; the next run recovers on its own.

Writes to the same DB the web UI reads, so results show up in the chart/stats.
"""
import asyncio
import logging
import sys

import config
import db
from scanner import _bucketize, _run_burst

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
log = logging.getLogger("survey")


async def _survey() -> None:
    # Guard against a hung scan so a cron/timer run can never wedge forever.
    detected = await asyncio.wait_for(_run_burst(), timeout=config.SCAN_DURATION + 30)
    buckets = _bucketize(detected)
    total = len(detected)

    conn = db.connect(config.DB_PATH)
    try:
        db.record_scan_summary(conn, total, buckets["near"], buckets["medium"], buckets["far"])
    finally:
        conn.close()

    log.info(
        "survey recorded: %d (near %d / med %d / far %d)",
        total, buckets["near"], buckets["medium"], buckets["far"],
    )


def main() -> int:
    try:
        asyncio.run(_survey())
        return 0
    except Exception:
        log.exception("survey failed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
