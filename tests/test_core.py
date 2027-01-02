from __future__ import annotations

import asyncio
import plistlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from anki_parser.anki.cache import CacheService
from anki_parser.anki.decks import DeckService
from anki_parser.anki.manager import CardManager
from anki_parser.anki.parser import ClipboardParser
from anki_parser.anki.schemas import AnkiNote, BatchPreview, DeckMatchResult, NoteFields
from anki_parser.core.autostart import (
    MACOS_LAUNCH_AGENT_LABEL,
    build_macos_launch_agent_plist,
    maybe_prompt_macos_autostart,
)
from anki_parser.core.exceptions import AnkiAPIError, AnkiConnectionError
from anki_parser.core.toast import MacOSToastService, ToastService
from anki_parser.core.utils import app_lifespan
from anki_parser.worker import resolve_unknown_decks, run_worker


class TestParser(unittest.TestCase):
    def test_multi_deck_parsing_and_grouping(self) -> None:
        text = """
===FRONT===
Front 0
===BACK===
Back 0
===END===

===DECK: English::B2 ===
===FRONT===
Front 1
===BACK===
Back 1
===END===
===FRONT===
Front 2
===BACK===
Back 2
===END===

===DECK: Idioms===
===FRONT===
Front 3
===BACK===
Back 3
===END===

===DECK: English::B2===
===FRONT===
Front 4
===BACK===
Back 4
===END===
"""
        cards = ClipboardParser.parse(text)
        self.assertEqual(
            [c.deck_name for c in cards],
            ["Default", "English::B2", "English::B2", "Idioms", "English::B2"],
        )
        batches = ClipboardParser.group_by_deck(cards)
        self.assertEqual(
            [(b.deck_name, len(b.cards)) for b in batches],
            [("Default", 1), ("English::B2", 2), ("Idioms", 1), ("English::B2", 1)],
        )

    def test_multiline_and_blank_deck_fallback(self) -> None:
        text = """
===DECK:    ===
===FRONT===
Line 1
Line 2
===BACK===
Back 1
Back 2
===END===
"""
        cards = ClipboardParser.parse(text)
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0].deck_name, "Default")
        self.assertEqual(cards[0].front, "Line 1\nLine 2")
        self.assertEqual(cards[0].back, "Back 1\nBack 2")


class TestDeckAndManagerFlow(unittest.IsolatedAsyncioTestCase):
    async def test_fuzzy_matching_and_refresh(self) -> None:
        fake_service = MagicMock()
        fake_service.get_deck_names = AsyncMock(
            return_value=["Default", "English", "Languages::English::Vocabulary"]
        )
        fake_service.get_deck_notes = AsyncMock(return_value=[])

        deck_service = DeckService(fake_service)
        cache = CacheService(fake_service)
        decks = await deck_service.warm_up()
        await cache.warm_up(decks=decks)
        mgr = CardManager(fake_service, cache, deck_service)

        # Case-sensitive exact check
        self.assertTrue(deck_service.match("English").exists)
        self.assertFalse(deck_service.match("english").exists)
        self.assertEqual(deck_service.match("english").suggested_deck, "English")
        self.assertEqual(deck_service.match("Englsih").suggested_deck, "English")
        self.assertEqual(
            deck_service.match("Vocabuary").suggested_deck,
            "Languages::English::Vocabulary",
        )

        # Fast path skips refresh when all decks exist
        known_batch = await mgr.prepare_batch(
            "===DECK: English===\n===FRONT===\nf\n===BACK===\nb\n===END==="
        )
        assert known_batch is not None
        self.assertEqual(await mgr.find_unknown_decks(known_batch), [])
        self.assertEqual(fake_service.get_deck_names.await_count, 1)

        # Newly created deck is picked up on refresh with no prompt
        fake_service.get_deck_names.return_value = [
            "Default",
            "English",
            "Languages::English::Vocabulary",
            "German::B2",
        ]
        new_batch = await mgr.prepare_batch(
            "===DECK: German::B2===\n===FRONT===\nf2\n===BACK===\nb2\n===END==="
        )
        assert new_batch is not None
        self.assertEqual(await mgr.find_unknown_decks(new_batch), [])
        self.assertEqual(fake_service.get_deck_names.await_count, 2)

        # Offline refresh falls back cleanly to cached snapshot
        fake_service.get_deck_names.side_effect = AnkiConnectionError("offline")
        typo_batch = await mgr.prepare_batch(
            "===DECK: Germn::B2===\n===FRONT===\nf3\n===BACK===\nb3\n===END==="
        )
        assert typo_batch is not None
        mismatches = await mgr.find_unknown_decks(typo_batch)
        self.assertEqual(len(mismatches), 1)
        self.assertEqual(mismatches[0].suggested_deck, "German::B2")

    async def test_partial_rejection_and_all_rejected(self) -> None:
        fake_service = MagicMock()
        fake_service.get_deck_names = AsyncMock(
            return_value=["English", "Idioms", "Default"]
        )
        fake_service.get_deck_notes = AsyncMock(
            return_value=[
                AnkiNote(
                    note_id=1,
                    model_name="Basic",
                    fields=NoteFields(Front="dup", Back="Duplicate Card"),
                    tags=[],
                )
            ]
        )
        fake_service.add_note = AsyncMock(return_value=10)

        deck_service = DeckService(fake_service)
        cache = CacheService(fake_service)
        await cache.warm_up(decks=await deck_service.warm_up())
        mgr = CardManager(fake_service, cache, deck_service)

        text = """
===DECK: UnknwnDrop===
===FRONT===
q0
===BACK===
Should Be Dropped
===END===
===DECK: AllDupes===
===FRONT===
qd
===BACK===
Duplicate Card
===END===
===DECK: English===
===FRONT===
q1
===BACK===
Kept Known Card
===END===
===DECK: Idiooms===
===FRONT===
q2
===BACK===
Remapped Card
===END===
"""
        batch = await mgr.prepare_batch(text)
        assert batch is not None
        with (
            patch("anki_parser.worker.manager", mgr),
            patch("anki_parser.worker.notifier") as mock_notifier,
        ):
            mock_notifier.prompt_deck_suggestion = AsyncMock(side_effect=[False, True])
            resolved = await resolve_unknown_decks(batch)
            assert resolved is not None
            self.assertEqual(resolved.new_cards_count, 2)
            self.assertEqual(resolved.first_card_preview, "Kept Known Card")
            self.assertEqual(resolved.unique_decks, ["English", "Idioms"])
            mock_notifier.notify_import_cancelled.assert_not_called()

        # Rejecting all unknown decks returns None and notifies cancellation
        only_unknown = await mgr.prepare_batch(
            "===DECK: BadOne===\n===FRONT===\nf\n===BACK===\nb\n===END==="
        )
        assert only_unknown is not None
        with (
            patch("anki_parser.worker.manager", mgr),
            patch("anki_parser.worker.notifier") as mock_notifier,
        ):
            mock_notifier.prompt_deck_suggestion = AsyncMock(return_value=False)
            self.assertIsNone(await resolve_unknown_decks(only_unknown))
            mock_notifier.notify_import_cancelled.assert_called_once()


class TestStartupAndPlatformNotifiers(unittest.IsolatedAsyncioTestCase):
    async def test_startup_cold_start_resilience(self) -> None:
        fake_http = MagicMock()
        fake_http.start = AsyncMock()
        fake_http.close = AsyncMock()
        fake_cache = MagicMock()
        fake_cache.is_initialized = False

        for exc in (AnkiConnectionError("offline"), AnkiAPIError("profile locked")):
            fake_decks = MagicMock()
            fake_decks.is_initialized = False
            fake_decks.warm_up = AsyncMock(side_effect=exc)
            with patch("anki_parser.core.utils.notifier.notify_error") as mock_err:
                async with app_lifespan(fake_http, fake_cache, fake_decks):
                    pass
                mock_err.assert_called_once()

        fake_decks = MagicMock()
        fake_decks.is_initialized = False
        fake_decks.warm_up = AsyncMock(side_effect=AnkiConnectionError("offline"))
        with (
            patch("anki_parser.worker.http_client", fake_http),
            patch("anki_parser.worker.anki_cache", fake_cache),
            patch("anki_parser.worker.anki_decks", fake_decks),
            patch("anki_parser.worker.poll_clipboard", new=AsyncMock()),
            patch("anki_parser.worker.notifier") as mock_worker_notifier,
            patch("anki_parser.core.utils.notifier") as mock_utils_notifier,
        ):
            await run_worker()
            mock_utils_notifier.notify_error.assert_called_once()
            mock_worker_notifier.notify_active.assert_not_called()

    async def test_windows_toast_safety(self) -> None:
        ts = ToastService()
        self.assertTrue(ts._button_clicked({"arguments": "http:Add"}, "Add"))
        self.assertFalse(ts._button_clicked({"arguments": None}, "Add"))
        self.assertFalse(ts._button_clicked(None, "Add"))

        failed_future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        failed_future.set_exception(RuntimeError("async toast boom"))
        with (
            patch.object(ts, "_play_sound"),
            patch("anki_parser.core.toast.toast", return_value=failed_future),
        ):
            ts.notify("Title", "Body")
            await asyncio.sleep(0)

    async def test_macos_notifier_dialog_and_argv(self) -> None:
        mac = MacOSToastService()
        self.assertTrue(mac._parse_dialog_button("Yes\n", "Yes"))
        self.assertFalse(mac._parse_dialog_button("No\n", "Yes"))
        self.assertFalse(mac._parse_dialog_button("", "Yes"))

        fake_proc = MagicMock()
        fake_proc.returncode = 0
        fake_proc.communicate = AsyncMock(return_value=(b"Yes\n", b""))
        with patch(
            "anki_parser.core.toast.asyncio.create_subprocess_exec",
            new=AsyncMock(return_value=fake_proc),
        ) as mock_exec:
            match = DeckMatchResult(
                requested_deck='Eng"lish [тест]',
                exists=False,
                suggested_deck="English::B2",
                score=0.85,
            )
            self.assertTrue(await mac.prompt_deck_suggestion(match))
            args = mock_exec.await_args.args
            self.assertEqual(args[0], "osascript")
            self.assertIn('Eng"lish [тест]', args[3])
            self.assertEqual(args[4], "No")
            self.assertEqual(args[5], "Yes")

        fake_batch = BatchPreview(
            total_parsed=1,
            new_cards_count=1,
            skipped_duplicates=0,
            first_card_preview="word",
            pending_cards=ClipboardParser.parse(
                "===DECK: English===\n===FRONT===\nf\n===BACK===\nb\n===END==="
            ),
        )
        on_confirm = AsyncMock(return_value=1)
        with (
            patch.object(mac, "_show_macos_dialog", new=AsyncMock(return_value=True)),
            patch.object(mac, "notify_success") as mock_success,
        ):
            await mac.prompt_batch_confirmation(fake_batch, on_confirm)
            on_confirm.assert_awaited_once_with(fake_batch)
            mock_success.assert_called_once_with(1, fake_batch)

    async def test_macos_launch_agent_plist_and_prompt_once(self) -> None:
        raw = build_macos_launch_agent_plist(
            ["/Applications/Anki Agent.app/Contents/MacOS/Anki Agent"],
            working_directory=Path("/Applications/Anki Agent.app/Contents/MacOS"),
        )
        parsed = plistlib.loads(raw)
        self.assertEqual(parsed["Label"], MACOS_LAUNCH_AGENT_LABEL)
        self.assertTrue(parsed["RunAtLoad"])
        self.assertFalse(parsed["KeepAlive"])
        self.assertEqual(parsed["LimitLoadToSessionType"], "Aqua")

        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / ".autostart_prompted"
            mock_notifier = MagicMock()
            mock_notifier.prompt_autostart_permission = AsyncMock(return_value=True)
            mock_notifier.notify = MagicMock()
            with (
                patch("anki_parser.core.autostart.sys.platform", "darwin"),
                patch("anki_parser.core.autostart.sys.frozen", True, create=True),
                patch(
                    "anki_parser.core.autostart.is_macos_autostart_enabled",
                    return_value=False,
                ),
                patch(
                    "anki_parser.core.autostart._get_prompt_marker_path",
                    return_value=marker,
                ),
                patch("anki_parser.core.autostart.enable_macos_autostart") as mock_en,
            ):
                await maybe_prompt_macos_autostart(mock_notifier)
                await maybe_prompt_macos_autostart(mock_notifier)
                mock_notifier.prompt_autostart_permission.assert_awaited_once()
                mock_en.assert_called_once_with(load_now=False)
                self.assertEqual(marker.read_text(encoding="utf-8").strip(), "enabled")


if __name__ == "__main__":
    unittest.main()
