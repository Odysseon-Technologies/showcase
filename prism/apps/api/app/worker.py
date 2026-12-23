"""Run with: python -m app.worker"""

import logging
import time

from app.db import sessions
from app.services.processing import process_one


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("prism.worker").info("worker started")
    while True:
        try:
            busy = process_one(sessions())
        except Exception:
            logging.getLogger("prism.worker").exception("unexpected worker error")
            busy = False
            time.sleep(3)
        if not busy:
            time.sleep(0.7)


if __name__ == "__main__":
    main()
