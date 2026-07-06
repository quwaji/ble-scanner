import asyncio
import logging
import sys

import config
import db
import web as webui


def setup_logging() -> None:
    fmt = logging.Formatter(
        fmt="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    wh = webui.WebLogHandler()
    wh.setFormatter(fmt)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(sh)
    root.addHandler(wh)


def main() -> None:
    setup_logging()
    log = logging.getLogger(__name__)
    conn = db.connect(config.DB_PATH)
    try:
        asyncio.run(_run(conn))
    except KeyboardInterrupt:
        log.info("Shutting down.")
    finally:
        conn.close()


async def _run(conn) -> None:
    # Web UI only. BLE scanning runs as a separate one-shot process (survey.py),
    # launched periodically by a systemd timer / cron, so a scan issue can never
    # take the web UI down.
    await webui.run_server(conn)


if __name__ == "__main__":
    main()
