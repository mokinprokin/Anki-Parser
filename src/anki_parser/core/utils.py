from __future__ import annotations

import html
import re
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from anki_parser.core.exceptions import AnkiAPIError, AnkiConnectionError

from .logger import logger
from .toast import notifier

if TYPE_CHECKING:
    from anki_parser.anki.cache import CacheService
    from anki_parser.anki.decks import DeckService

    from .http_client import HttpClient


def resolve_asset_path(filename: str) -> Path:
    """Resolve asset paths cleanly both in source mode and PyInstaller frozen builds."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "assets" / filename
    return Path(__file__).resolve().parent.parent.parent.parent / "assets" / filename


icon_path = resolve_asset_path("toast_img.jpg")
LOCAL_ICON_PATH = icon_path.as_uri() if icon_path.exists() else None


def clean_html(raw_html: str) -> str:
    """Strip HTML tags, Angular attributes, and normalize whitespaces."""
    if not raw_html:
        return ""

    text = re.sub(r"<(br|p|div|li)[^>]*>", "\n", raw_html, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)

    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line).strip()

def load_file(file_name: str) -> str:
    file_path = Path(__file__).parent / file_name
    return file_path.read_text(encoding="utf-8").strip()


@asynccontextmanager
async def app_lifespan(
    http_client: HttpClient,
    cache: CacheService,
    deck_service: DeckService | None = None,
):
    logger.info("Initializing HTTP client and connection pool...")
    try:
        await http_client.start()
        try:
            if deck_service is not None:
                decks = await deck_service.warm_up()
                await cache.warm_up(decks=decks)
                logger.info(
                    "Startup warm-up complete: %d cards, %d decks",
                    len(cache.cached_backs),
                    len(deck_service.decks),
                )
            else:
                await cache.warm_up()
                logger.info(
                    "Cache warmed up successfully: %d items", len(cache.cached_backs)
                )
        except AnkiConnectionError:
            logger.warning("Anki is not running at startup. Cache will be cold.")
            notifier.notify_error(
                "Anki app didn't start. Please, open Anki to start working."
            )
        except AnkiAPIError as exc:
            logger.warning(
                "AnkiConnect is not ready at startup (%s). Cache will be cold.", exc
            )
            notifier.notify_error(
                "Anki is not ready yet (make sure your profile is open)."
            )
        yield
    finally:
        logger.info("Shutting down HTTP client...")
        await http_client.close()
