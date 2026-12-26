import asyncio
import sys
import winsound
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from win11toast import toast, toast_async

from anki_parser.anki.schemas import BatchPreview, DeckMatchResult
from anki_parser.base import BaseExecutionComponent


def _resolve_icon_uri() -> str | None:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        icon_path = Path(sys._MEIPASS) / "assets" / "toast_img.jpg"
    else:
        icon_path = (
            Path(__file__).resolve().parent.parent.parent.parent
            / "assets"
            / "toast_img.jpg"
        )
    return icon_path.as_uri() if icon_path.exists() else None


LOCAL_ICON = _resolve_icon_uri()


def _noop(*_args: Any, **_kwargs: Any) -> None:
    """No-op callback for win11toast to avoid printing when stdout is None (pythonw.exe)."""


class ToastService(BaseExecutionComponent):
    def __init__(self) -> None:
        self._app_id = "Anki Agent"

    def _play_sound(self, is_error: bool = False) -> None:
        try:
            if is_error:
                winsound.MessageBeep(winsound.MB_ICONHAND)
            else:
                winsound.MessageBeep(winsound.MB_OK)
        except (OSError, RuntimeError) as exc:
            self.logger.warning("Failed to play notification sound: %s", exc)

    def _show_toast(self, **kwargs: Any) -> None:
        """
        Safely dispatch a fire-and-forget Windows toast notification.
        Prevents WinRT/boot-timing failures from crashing the background worker.
        """
        try:
            result = toast(
                app_id=self._app_id,
                icon=LOCAL_ICON,
                on_click=_noop,
                on_dismissed=_noop,
                on_failed=_noop,
                **kwargs,
            )
            if isinstance(result, asyncio.Future):
                result.add_done_callback(self._log_toast_future_error)
        except Exception as exc:  # noqa: BLE001
            self.logger.error("Failed to display Windows notification: %s", exc)

    def _log_toast_future_error(self, future: asyncio.Future[Any]) -> None:
        if future.cancelled():
            return
        exc = future.exception()
        if exc is not None:
            self.logger.error("Async Windows notification failed: %s", exc)

    async def _show_toast_async(self, **kwargs: Any) -> Any:
        try:
            return await toast_async(
                app_id=self._app_id,
                icon=LOCAL_ICON,
                on_click=_noop,
                on_dismissed=_noop,
                on_failed=_noop,
                **kwargs,
            )
        except Exception as exc:  # noqa: BLE001
            self.logger.error("Failed to display interactive notification: %s", exc)
            return None

    @staticmethod
    def _button_clicked(response: Any, label: str) -> bool:
        """Safely inspect a win11toast activation response for a clicked button."""
        if not isinstance(response, dict):
            return False
        args = response.get("arguments")
        if not isinstance(args, str):
            return False
        normalized = args.strip().rstrip("/")
        return normalized == label or normalized.endswith(f":{label}")

    def notify(self, title: str, body: str) -> None:
        self._play_sound(is_error=False)
        self._show_toast(
            title=title,
            body=body,
            duration="short",
        )

    def notify_active(self, cached_count: int, deck_count: int | None = None) -> None:
        self._play_sound(is_error=False)
        body = (
            f"{cached_count} existing cards across {deck_count} deck(s) tracked."
            if deck_count is not None
            else f"{cached_count} existing cards tracked."
        )
        self._show_toast(
            title="Anki Agent Active",
            body=body,
            duration="short",
        )

    def notify_duplicates_skipped(self, skipped_count: int) -> None:
        self._play_sound(is_error=False)
        self._show_toast(
            title="Anki Agent",
            body=f"Skipped {skipped_count} duplicate card(s).",
            duration="short",
        )

    def notify_import_cancelled(self, reason: str) -> None:
        self._play_sound(is_error=False)
        self._show_toast(
            title="Import Canceled",
            body=reason,
            duration="short",
        )

    def notify_success(self, added_count: int, batch: BatchPreview) -> None:
        self._play_sound(is_error=False)
        deck_label = "Decks" if len(batch.unique_decks) > 1 else "Deck"
        body = (
            f"Successfully added {added_count} card(s) to Anki!\n"
            f'Preview: "{batch.first_card_preview}"\n'
            f"{deck_label}: {batch.deck_summary}"
        )
        self._show_toast(
            title="Import Completed",
            body=body,
            duration="short",
        )

    def notify_error(self, message: str) -> None:
        self._play_sound(is_error=True)
        self._show_toast(
            title="Anki Agent Error",
            body=message,
            button="Cancel",
            duration="short",
        )

    async def prompt_deck_suggestion(self, match: DeckMatchResult) -> bool:
        """
        Notify the user that a requested deck does not exist and propose the
        closest existing Anki deck from the cache.
        """
        if not match.suggested_deck:
            self.notify_error(
                f'Deck "{match.requested_deck}" does not exist and no Anki decks are loaded.'
            )
            return False

        self._play_sound(is_error=False)
        body_text = (
            f'Deck "{match.requested_deck}" does not exist in Anki.\n'
            f'Did you mean: "{match.suggested_deck}"?\n'
            "Add these cards to this deck?"
        )
        response: Any = await self._show_toast_async(
            title="Deck Not Found",
            body=body_text,
            buttons=["Yes", "No"],
            duration="long",
        )
        if self._button_clicked(response, "Yes"):
            self.logger.info(
                "User confirmed remapping deck '%s' -> '%s'.",
                match.requested_deck,
                match.suggested_deck,
            )
            return True

        self.logger.info(
            "Deck suggestion rejected or expired for '%s': %r",
            match.requested_deck,
            response,
        )
        return False

    async def prompt_batch_confirmation(
        self,
        batch: BatchPreview,
        on_confirm: Callable[[BatchPreview], Awaitable[int]],
    ) -> None:
        self._play_sound(is_error=False)
        deck_label = "Decks" if len(batch.unique_decks) > 1 else "Deck"
        body_text = (
            f"Found {batch.new_cards_count} new card(s) (Skipped: {batch.skipped_duplicates})\n"
            f'Preview: "{batch.first_card_preview}"\n'
            f"{deck_label}: {batch.deck_summary}"
        )
        response: Any = await self._show_toast_async(
            title="Confirm Card Import?",
            body=body_text,
            buttons=["Add", "Dismiss"],
            duration="long",
        )
        if self._button_clicked(response, "Add"):
            added = await on_confirm(batch)
            self.notify_success(added, batch)
        else:
            self.logger.info("Batch import dismissed or expired. %r", response)


notifier = ToastService()
