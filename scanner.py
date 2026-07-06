import asyncio
import logging
import sqlite3

from bleak import BleakScanner
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from bleak.exc import BleakError

import config
import db

logger = logging.getLogger(__name__)


def rssi_label(rssi: int) -> str:
    if rssi > -60:
        return "near"
    if rssi > -80:
        return "medium"
    return "far"


async def _stop_scanner(scanner: BleakScanner) -> None:
    """Stop discovery, retrying on BlueZ's transient InProgress error.

    Active discovery is started and stopped once per burst. A stop that fails
    leaves the session running and can wedge the adapter across bursts, so retry
    until it lands.
    """
    for attempt in range(1, 4):
        try:
            await scanner.stop()
            return
        except BleakError as e:
            logger.warning("scanner.stop() failed (attempt %d/3): %s", attempt, e)
            await asyncio.sleep(1)
    logger.error("scanner.stop() never succeeded; BLE adapter may need a reset")


async def _run_burst() -> dict[str, int]:
    """Active-scan for SCAN_DURATION seconds; return {mac: best_rssi}.

    A fresh active discovery each burst is deliberate: BlueZ only reports a device
    once per discovery session, so restarting is how we re-survey. Active mode
    (bleak's default) also casts a wider net than the passive Flags-pattern
    monitor, at the cost of start/stop churn.
    """
    detected: dict[str, int] = {}

    def callback(device: BLEDevice, adv: AdvertisementData) -> None:
        # Skip BlueZ's -127 / None "no RSSI" sentinel so buckets reflect real signal.
        if adv.rssi is None or adv.rssi <= -127:
            return
        mac = device.address.upper()
        if mac not in detected or adv.rssi > detected[mac]:
            detected[mac] = adv.rssi

    scanner = BleakScanner(detection_callback=callback)  # active scan (default)
    await scanner.start()
    try:
        await asyncio.sleep(config.SCAN_DURATION)
    finally:
        await _stop_scanner(scanner)

    return detected


def _bucketize(detected: dict[str, int]) -> dict[str, int]:
    buckets = {"near": 0, "medium": 0, "far": 0}
    for rssi in detected.values():
        buckets[rssi_label(rssi)] += 1
    return buckets


async def scan_loop(conn: sqlite3.Connection) -> None:
    logger.info("BLE scanner started (active summary). duration=%ds interval=%ds",
                int(config.SCAN_DURATION), config.SCAN_INTERVAL)
    while True:
        try:
            logger.info("--- Scanning (active) for %ds ---", int(config.SCAN_DURATION))
            detected = await _run_burst()
            b = _bucketize(detected)
            total = len(detected)
            db.record_scan_summary(conn, total, b["near"], b["medium"], b["far"])
            logger.info(
                "--- Found %d (near %d / med %d / far %d) ---",
                total, b["near"], b["medium"], b["far"],
            )
        except Exception:
            # A failed burst (BlueZ error, DB error, ...) must not kill the loop
            # and the web UI with it. Log the traceback and try again next cycle.
            logger.exception("Scan burst failed; continuing")

        await asyncio.sleep(config.SCAN_INTERVAL)
