import asyncio

import pyperclip

from anki_parser.anki.cache import anki_cache
from anki_parser.anki.decks import anki_decks
from anki_parser.anki.manager import manager
from anki_parser.anki.parser import ClipboardParser
from anki_parser.anki.schemas import BatchPreview
from anki_parser.core.exceptions import AnkiAPIError, AnkiConnectionError
from anki_parser.core.http_client import http_client
from anki_parser.core.logger import logger
from anki_parser.core.toast import notifier
from anki_parser.core.utils import app_lifespan


async def resolve_unknown_decks(batch: BatchPreview) -> BatchPreview | None:
    """
    Validate all unique decks referenced by new cards before import confirmation.
    Accepted unknown decks are remapped to the suggested deck; rejected unknown
    decks are excluded while keeping valid and accepted decks. Returns None only
    when no cards remain after filtering.
    """
    mismatches = await manager.find_unknown_decks(batch)
    if not mismatches:
        return batch

    deck_mapping: dict[str, str] = {}
    excluded_decks: set[str] = set()

    for mismatch in mismatches:
        accepted = await notifier.prompt_deck_suggestion(mismatch)
        if accepted and mismatch.suggested_deck:
            deck_mapping[mismatch.requested_deck] = mismatch.suggested_deck
        else:
            logger.info(
                "Skipping unknown deck '%s' because suggestion was rejected.",
                mismatch.requested_deck,
            )
            excluded_decks.add(mismatch.requested_deck)

    resolved = batch.remap_decks(deck_mapping, excluded_decks=excluded_decks)
    if not resolved.has_new_cards:
        skipped_list = ", ".join(sorted(excluded_decks))
        logger.info("Import canceled; no cards left after rejecting decks: %s", skipped_list)
        notifier.notify_import_cancelled(
            f"All unknown deck(s) were rejected ({skipped_list}). No cards were added."
        )
        return None

    if excluded_decks:
        dropped_count = batch.new_cards_count - resolved.new_cards_count
        logger.info(
            "Excluded %d card(s) from rejected deck(s) %s; proceeding with %d card(s).",
            dropped_count,
            ", ".join(sorted(excluded_decks)),
            resolved.new_cards_count,
        )

    return resolved


async def poll_clipboard() -> None:
    logger.info("Clipboard listener active...")
    last_processed = ""

    while True:
        try:
            current_clipboard = str(pyperclip.paste())
            if current_clipboard != last_processed and ClipboardParser.might_contain_cards(current_clipboard):
                last_processed = current_clipboard

                batch = await manager.prepare_batch(current_clipboard)

                if not batch or not batch.has_new_cards:
                    if batch and batch.skipped_duplicates > 0:
                        notifier.notify_duplicates_skipped(batch.skipped_duplicates)
                    pyperclip.copy("")
                    last_processed = ""
                    continue

                resolved_batch = await resolve_unknown_decks(batch)
                if resolved_batch is None:
                    pyperclip.copy("")
                    last_processed = ""
                    continue

                await notifier.prompt_batch_confirmation(
                    batch=resolved_batch,
                    on_confirm=manager.commit_batch,
                )
                pyperclip.copy("")
                last_processed = ""

        except AnkiConnectionError as exc:
            logger.warning("Anki is unreachable while processing clipboard: %s", exc)
            notifier.notify_error(
                "Anki is not running. Open Anki and copy the cards again."
            )
        except AnkiAPIError as exc:
            logger.warning("AnkiConnect rejected request: %s", exc)
            notifier.notify_error(f"Anki error: {exc}")
        except Exception as exc: #noqa
            logger.error("Clipboard loop fault: %s", exc)

        await asyncio.sleep(1)


async def run_worker() -> None:
    async with app_lifespan(http_client, anki_cache, anki_decks):
        if anki_cache.is_initialized and anki_decks.is_initialized:
            notifier.notify_active(len(anki_cache.cached_backs), len(anki_decks.decks))
        else:
            logger.info("Worker running in standby mode until Anki is opened.")
        await poll_clipboard()


if __name__ == "__main__":
    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        logger.info("Worker stopped by user.")
    except Exception:
        logger.exception("Fatal worker crash.")
        raise
