import asyncio

from anki_parser.core.logger import logger
from anki_parser.worker import run_worker


def main() -> None:
    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        logger.info("Worker stopped by user.")
    except Exception:
        logger.exception("Fatal worker crash.")
        raise


if __name__ == "__main__":
    main()
