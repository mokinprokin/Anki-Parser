from anki_parser.anki.schemas import BatchPreview, DeckMatchResult, NoteCreateRequest
from anki_parser.base import BaseExecutionComponent
from anki_parser.core.exceptions import AnkiAPIError, AnkiConnectionError

from .cache import CacheService, anki_cache
from .decks import DeckService, anki_decks
from .parser import ClipboardParser
from .service import AnkiService, anki_service


class CardManager(BaseExecutionComponent):
    def __init__(
        self,
        anki_service: AnkiService,
        cache: CacheService,
        deck_service: DeckService = anki_decks,
    ) -> None:
        self.anki_service = anki_service
        self.cache = cache
        self.deck_service = deck_service

    async def prepare_batch(self, text: str) -> BatchPreview | None:
        requests = ClipboardParser.parse(text)
        if not requests:
            return None

        pending_cards: list[NoteCreateRequest] = []
        skipped_count = 0

        for req in requests:
            if await self.cache.exists(req.back):
                skipped_count += 1
            else:
                pending_cards.append(req)

        deck_batches = ClipboardParser.group_by_deck(pending_cards)

        first_preview = "N/A"
        if pending_cards:
            raw_back = pending_cards[0].back.replace("\n", " ").strip()
            first_preview = (raw_back[:47] + "...") if len(raw_back) > 50 else raw_back

        self.logger.info(
            "Prepared batch: %d new across %d deck batch(es), %d duplicates detected.",
            len(pending_cards),
            len(deck_batches),
            skipped_count,
        )

        return BatchPreview(
            total_parsed=len(requests),
            new_cards_count=len(pending_cards),
            skipped_duplicates=skipped_count,
            first_card_preview=first_preview,
            pending_cards=pending_cards,
            deck_batches=deck_batches,
        )

    async def find_unknown_decks(self, batch: BatchPreview) -> list[DeckMatchResult]:
        """
        Validate every unique deck referenced by new cards in the batch.

        Fast path checks the cached snapshot; if any deck is missing, refreshes
        the deck list from AnkiConnect once before re-checking and computing
        fuzzy suggestions against the updated list.
        """
        unknown_names = [
            deck_name
            for deck_name in batch.unique_decks
            if not self.deck_service.exists(deck_name)
        ]
        if not unknown_names:
            return []

        await self.deck_service.refresh()

        mismatches: list[DeckMatchResult] = []
        for deck_name in unknown_names:
            result = self.deck_service.match(deck_name)
            if not result.exists:
                mismatches.append(result)
        return mismatches

    async def commit_batch(self, batch: BatchPreview) -> int:
        added_count = 0
        batches = batch.deck_batches or ClipboardParser.group_by_deck(
            batch.pending_cards
        )
        self.logger.info(
            "Committing %d card(s) across %d deck batch(es): %s",
            len(batch.pending_cards),
            len(batches),
            batch.deck_summary,
        )

        for deck_batch in batches:
            self.logger.info(
                "Adding %d card(s) to deck '%s'...",
                len(deck_batch.cards),
                deck_batch.deck_name,
            )
            for req in deck_batch.cards:
                try:
                    await self.anki_service.add_note(req)
                    await self.cache.add(req.back)
                    added_count += 1
                except AnkiAPIError as exc:
                    self.logger.error(
                        "Skipping malformed card '%s' (deck '%s'): %s",
                        req.front,
                        req.deck_name,
                        exc,
                    )
                except AnkiConnectionError:
                    self.logger.critical("Anki connection severed during batch commit.")
                    raise

        self.logger.info("Committed %d cards to Anki.", added_count)
        return added_count


manager = CardManager(anki_service, anki_cache, anki_decks)
