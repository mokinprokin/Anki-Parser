from collections.abc import Collection, Mapping
from itertools import groupby

from pydantic import BaseModel, ConfigDict, Field


class NoteCreateRequest(BaseModel):
    deck_name: str = Field(..., description="Target Anki deck name")
    front: str = Field(..., description="Content for the Front field")
    back: str = Field(..., description="Content for the Back field")
    tags: list[str] = Field(default_factory=lambda: ["mcp-auto"])


class NoteUpdateRequest(BaseModel):
    note_id: int = Field(..., description="Internal Anki Note ID")
    fields: dict[str, str] = Field(
        ..., description="Key-value map of fields to update (e.g. {'Front': 'new'})"
    )


class TagsAddRequest(BaseModel):
    note_ids: list[int] = Field(..., description="List of note IDs to tag")
    tags: str = Field(..., description="Space-separated string of tags")


class NoteFields(BaseModel):
    front: str = Field(default="", alias="Front")
    back: str = Field(default="", alias="Back")

    model_config = ConfigDict(
        populate_by_name=True,
        extra="allow",
    )


class AnkiNote(BaseModel):
    note_id: int = Field(alias="note_id")
    model_name: str
    fields: NoteFields
    tags: list[str]


class AnkiCard(BaseModel):
    card_id: int
    note_id: int
    interval: int = Field(description="Days until next review")
    reps: int = Field(description="Total number of reviews")
    due: int = Field(description="Due date or queue state")
    fields: dict[str, str]

class DeckBatch(BaseModel):
    deck_name: str
    cards: list[NoteCreateRequest]


class DeckMatchResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    requested_deck: str
    exists: bool
    suggested_deck: str | None = None
    score: float = 0.0


class BatchPreview(BaseModel):
    total_parsed: int
    new_cards_count: int
    skipped_duplicates: int
    first_card_preview: str
    pending_cards: list[NoteCreateRequest]
    deck_batches: list[DeckBatch] = Field(default_factory=list)

    @property
    def has_new_cards(self) -> bool:
        return self.new_cards_count > 0

    @property
    def unique_decks(self) -> list[str]:
        return list(dict.fromkeys(card.deck_name for card in self.pending_cards))

    @property
    def deck_summary(self) -> str:
        decks = self.unique_decks
        if not decks:
            return "N/A"
        if len(decks) == 1:
            return decks[0]
        return ", ".join(decks)

    def remap_decks(
        self,
        mapping: Mapping[str, str],
        excluded_decks: Collection[str] = (),
    ) -> "BatchPreview":
        """
        Return a new BatchPreview with rejected decks removed, accepted decks
        remapped, adjacent runs coalesced, and preview metadata refreshed.
        """
        if not mapping and not excluded_decks:
            return self

        excluded = set(excluded_decks)
        updated_cards = [
            card.model_copy(update={"deck_name": mapping[card.deck_name]})
            if card.deck_name in mapping
            else card
            for card in self.pending_cards
            if card.deck_name not in excluded
        ]
        updated_batches = [
            DeckBatch(deck_name=deck_name, cards=list(group))
            for deck_name, group in groupby(
                updated_cards, key=lambda card: card.deck_name
            )
        ]

        first_preview = "N/A"
        if updated_cards:
            raw_back = updated_cards[0].back.replace("\n", " ").strip()
            first_preview = (raw_back[:47] + "...") if len(raw_back) > 50 else raw_back

        return self.model_copy(
            update={
                "new_cards_count": len(updated_cards),
                "first_card_preview": first_preview,
                "pending_cards": updated_cards,
                "deck_batches": updated_batches,
            }
        )
