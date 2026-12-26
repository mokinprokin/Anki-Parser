from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable
from difflib import SequenceMatcher

from anki_parser.base import BaseExecutionComponent
from anki_parser.core.exceptions import AnkiConnectionError

from .schemas import DeckMatchResult
from .service import AnkiService, anki_service

_WHITESPACE_RE = re.compile(r"\s+")
_HIERARCHY_SEP = "::"


def _normalize(text: str) -> str:
    """Normalize Unicode, collapse whitespace, and casefold for comparison."""
    normalized = unicodedata.normalize("NFKC", text)
    return _WHITESPACE_RE.sub(" ", normalized).strip().casefold()


def _damerau_levenshtein_distance(source: str, target: str) -> int:
    """
    Compute Optimal String Alignment (restricted Damerau-Levenshtein) distance.
    Captures insertions, deletions, substitutions, and adjacent transpositions.
    """
    if source == target:
        return 0
    src_len, tgt_len = len(source), len(target)
    if src_len == 0:
        return tgt_len
    if tgt_len == 0:
        return src_len

    # Rolling 3-row DP table keeps memory O(min(m, n)) without losing transposition checks.
    prev_prev = [0] * (tgt_len + 1)
    prev = list(range(tgt_len + 1))

    for i in range(1, src_len + 1):
        curr = [i] + [0] * tgt_len
        src_char = source[i - 1]
        for j in range(1, tgt_len + 1):
            tgt_char = target[j - 1]
            cost = 0 if src_char == tgt_char else 1
            best = min(
                prev[j] + 1,  # deletion
                curr[j - 1] + 1,  # insertion
                prev[j - 1] + cost,  # substitution
            )
            if (
                i > 1
                and j > 1
                and src_char == target[j - 2]
                and source[i - 2] == tgt_char
            ):
                best = min(best, prev_prev[j - 2] + cost)  # transposition
            curr[j] = best
        prev_prev, prev = prev, curr

    return prev[tgt_len]


def _edit_similarity(source: str, target: str) -> float:
    max_len = max(len(source), len(target))
    if max_len == 0:
        return 1.0
    return 1.0 - (_damerau_levenshtein_distance(source, target) / max_len)


def _char_multiset_dice(source: str, target: str) -> float:
    """Dice coefficient over character multisets (order-independent overlap)."""
    if not source and not target:
        return 1.0
    if not source or not target:
        return 0.0
    src_counts = Counter(source)
    tgt_counts = Counter(target)
    overlap = sum((src_counts & tgt_counts).values())
    return (2.0 * overlap) / (len(source) + len(target))


def _ngram_dice(source: str, target: str, n: int = 2) -> float:
    """Dice coefficient over character n-grams (captures local character order)."""
    if len(source) < n or len(target) < n:
        return 1.0 if source == target else 0.0
    src_grams = Counter(source[i : i + n] for i in range(len(source) - n + 1))
    tgt_grams = Counter(target[i : i + n] for i in range(len(target) - n + 1))
    overlap = sum((src_grams & tgt_grams).values())
    total = (len(source) - n + 1) + (len(target) - n + 1)
    return (2.0 * overlap) / total


def score_deck_similarity(query: str, candidate: str) -> float:
    """
    Compute a weighted similarity score in [0.0, 1.0] between a user-entered
    deck name and an existing Anki deck name.

    Combines:
    - Damerau-Levenshtein similarity (typos & transpositions)
    - SequenceMatcher ratio (longest ordered character blocks)
    - Character bigram Dice (local character order)
    - Character multiset Dice (raw character overlap)
    - Leaf subdeck boost when matching Anki hierarchies (e.g. 'Parent::Child')
    """
    norm_query = _normalize(query)
    norm_candidate = _normalize(candidate)

    if not norm_query or not norm_candidate:
        return 0.0
    if norm_query == norm_candidate:
        return 0.9999 if query != candidate else 1.0

    def _pair_score(a: str, b: str) -> float:
        edit_sim = _edit_similarity(a, b)
        seq_ratio = SequenceMatcher(None, a, b, autojunk=False).ratio()
        bigram_sim = _ngram_dice(a, b, n=2)
        char_sim = _char_multiset_dice(a, b)

        base = (
            0.35 * edit_sim
            + 0.30 * seq_ratio
            + 0.20 * bigram_sim
            + 0.15 * char_sim
        )
        if a in b or b in a:
            shorter = min(len(a), len(b))
            longer = max(len(a), len(b))
            base = max(base, 0.55 + 0.35 * (shorter / longer))
        return min(base, 0.9998)

    full_score = _pair_score(norm_query, norm_candidate)

    # For hierarchical Anki decks ("Languages::English::Vocab"), also compare
    # against the leaf deck name when the query doesn't include a hierarchy path.
    if _HIERARCHY_SEP not in norm_query and _HIERARCHY_SEP in norm_candidate:
        leaf = norm_candidate.rsplit(_HIERARCHY_SEP, 1)[-1].strip()
        leaf_score = _pair_score(norm_query, leaf) * 0.98
        return max(full_score, leaf_score)

    return full_score


class DeckService(BaseExecutionComponent):
    """
    Maintains a startup snapshot of existing Anki deck names and resolves
    mismatched deck references using fuzzy character-similarity matching.
    """

    def __init__(self, service: AnkiService) -> None:
        self.service = service
        self._decks: tuple[str, ...] = ()
        self._deck_set: frozenset[str] = frozenset()
        self._is_initialized: bool = False

    @property
    def decks(self) -> tuple[str, ...]:
        return self._decks

    @property
    def is_initialized(self) -> bool:
        return self._is_initialized

    async def warm_up(self, decks: Iterable[str] | None = None) -> list[str]:
        """Load and cache the deck snapshot once at startup."""
        loaded = (
            list(decks) if decks is not None else await self.service.get_deck_names()
        )
        unique_ordered = tuple(dict.fromkeys(str(name) for name in loaded))
        self._decks = unique_ordered
        self._deck_set = frozenset(unique_ordered)
        self._is_initialized = True
        self.logger.info("Deck registry warmed up: %d deck(s) loaded.", len(self._decks))
        return list(self._decks)

    async def refresh(self) -> list[str]:
        """
        Re-fetch the deck list from AnkiConnect and atomically replace the cache.
        Falls back to the existing snapshot if AnkiConnect is temporarily unreachable.
        """
        try:
            fresh_decks = await self.service.get_deck_names()
        except AnkiConnectionError as exc:
            self.logger.warning(
                "Failed to refresh deck list from Anki (%s); keeping %d cached deck(s).",
                exc,
                len(self._decks),
            )
            return list(self._decks)

        return await self.warm_up(decks=fresh_decks)

    def exists(self, deck_name: str) -> bool:
        """Strictly case-sensitive check against the cached deck snapshot."""
        return deck_name in self._deck_set

    def suggest(self, deck_name: str) -> tuple[str | None, float]:
        """
        Return (best_matching_deck, score) from the cached deck snapshot.
        Returns (None, 0.0) only when no decks are cached.
        """
        if not self._decks:
            return None, 0.0

        def _rank_key(candidate: str) -> tuple[float, float, int, str]:
            score = score_deck_similarity(deck_name, candidate)
            case_sensitive_ratio = SequenceMatcher(
                None, deck_name, candidate, autojunk=False
            ).ratio()
            length_penalty = -abs(len(candidate) - len(deck_name))
            return (score, case_sensitive_ratio, length_penalty, candidate)

        best_candidate = max(self._decks, key=_rank_key)
        best_score = score_deck_similarity(deck_name, best_candidate)
        return best_candidate, best_score

    def match(self, deck_name: str) -> DeckMatchResult:
        """Validate a deck name against the cached deck snapshot and suggest if missing."""
        if self.exists(deck_name):
            return DeckMatchResult(
                requested_deck=deck_name,
                exists=True,
                suggested_deck=deck_name,
                score=1.0,
            )

        suggested, score = self.suggest(deck_name)
        return DeckMatchResult(
            requested_deck=deck_name,
            exists=False,
            suggested_deck=suggested,
            score=round(score, 4),
        )


anki_decks = DeckService(anki_service)
