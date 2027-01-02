import asyncio
import sys

from anki_parser.core.autostart import (
    disable_macos_autostart,
    enable_macos_autostart,
    maybe_prompt_macos_autostart,
)
from anki_parser.core.logger import logger
from anki_parser.core.toast import notifier
from anki_parser.worker import run_worker


async def _run() -> None:
    await maybe_prompt_macos_autostart(notifier)
    await run_worker()


def main() -> None:
    if sys.platform == "darwin":
        if "--enable-autostart" in sys.argv:
            enable_macos_autostart(load_now=True)
            notifier.notify(
                "Autostart Enabled",
                "Anki Agent will start automatically when you log in.",
            )
            return
        if "--disable-autostart" in sys.argv:
            disable_macos_autostart()
            notifier.notify(
                "Autostart Disabled",
                "Anki Agent has been removed from Login Items.",
            )
            return

    try:
        asyncio.run(_run())
    except KeyboardInterrupt:
        logger.info("Worker stopped by user.")
    except Exception:
        logger.exception("Fatal worker crash.")
        raise


if __name__ == "__main__":
    main()
