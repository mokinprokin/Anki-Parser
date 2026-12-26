import re
from collections.abc import Iterable
from itertools import groupby

from anki_parser.anki.schemas import DeckBatch, NoteCreateRequest
from anki_parser.core.config import settings


class ClipboardParser:
    DECK_PATTERN = re.compile(r"===DECK:[ \t]*([^\r\n]+?)[ \t]*===")
    CARD_PATTERN = re.compile(
        r"===FRONT===\s*(.*?)\s*===BACK===\s*(.*?)\s*===END===", re.DOTALL
    )
    TOKEN_PATTERN = re.compile(
        r"===DECK:[ \t]*(?P<deck>[^\r\n]+?)[ \t]*==="
        r"|(?s:===FRONT===\s*(?P<front>.*?)\s*===BACK===\s*(?P<back>.*?)\s*===END===)"
    )

    @classmethod
    def parse(cls, text: str) -> list[NoteCreateRequest]:
        """
        Parse clipboard text in a single linear pass, assigning each card
        to the most recent preceding ===DECK: ...=== directive.
        """
        if not text:
            return []

        current_deck = settings.default_deck
        parsed_requests: list[NoteCreateRequest] = []

        for match in cls.TOKEN_PATTERN.finditer(text):
            deck_value = match.group("deck")
            if deck_value is not None:
                cleaned_deck = deck_value.strip()
                current_deck = cleaned_deck or settings.default_deck
                continue

            front = match.group("front").strip()
            back = match.group("back").strip()
            parsed_requests.append(
                NoteCreateRequest(
                    deck_name=current_deck,
                    front=front,
                    back=back,
                )
            )

        return parsed_requests

    @staticmethod
    def group_by_deck(cards: Iterable[NoteCreateRequest]) -> list[DeckBatch]:
        """
        Group contiguous cards belonging to the same deck into ordered batches
        using itertools.groupby (preserves deck switch boundaries).
        """
        return [
            DeckBatch(deck_name=deck_name, cards=list(group))
            for deck_name, group in groupby(cards, key=lambda card: card.deck_name)
        ]

    @staticmethod
    def might_contain_cards(text: str) -> bool:
        return "===FRONT===" in text and "===BACK===" in text and "===END===" in text
