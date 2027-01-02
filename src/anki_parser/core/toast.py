from __future__ import annotations

import asyncio
import subprocess
import sys
from collections.abc import Awaitable, Callable
from typing import Any

from anki_parser.anki.schemas import BatchPreview, DeckMatchResult
from anki_parser.base import BaseExecutionComponent

from .paths import resolve_asset_path

if sys.platform == "win32":
    import winsound

    from win11toast import toast, toast_async
else:
    winsound = None
    toast = None
    toast_async = None


def _resolve_icon_uri() -> str | None:
    icon_path = resolve_asset_path("toast_img.jpg")
    return icon_path.as_uri() if icon_path.exists() else None


LOCAL_ICON = _resolve_icon_uri()


def _noop(*_args: Any, **_kwargs: Any) -> None:
    """No-op callback for win11toast to avoid printing when stdout is None (pythonw.exe)."""


class ToastService(BaseExecutionComponent):
    """Windows native toast notification service backed by win11toast."""

    def __init__(self) -> None:
        self._app_id = "Anki Agent"

    def _play_sound(self, is_error: bool = False) -> None:
        if winsound is None:
            return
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
        if toast is None:
            self.logger.info(
                "Notification [%s]: %s",
                kwargs.get("title", ""),
                kwargs.get("body", ""),
            )
            return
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
        if toast_async is None:
            self.logger.info(
                "Interactive notification skipped (unsupported platform): %s",
                kwargs.get("title", ""),
            )
            return None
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

    async def prompt_autostart_permission(self) -> bool:
        """Used on macOS first launch; Windows manages autostart in the setup wizard."""
        return False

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


_MACOS_NOTIFY_SCRIPT = """\
on run argv
    set notifTitle to item 1 of argv
    set notifBody to item 2 of argv
    set notifSound to item 3 of argv
    display notification notifBody with title notifTitle sound name notifSound
end run
"""

_MACOS_DIALOG_SCRIPT = """\
on run argv
    set dlgTitle to item 1 of argv
    set dlgBody to item 2 of argv
    set cancelBtn to item 3 of argv
    set confirmBtn to item 4 of argv
    set dialogResult to display dialog dlgBody with title dlgTitle buttons {cancelBtn, confirmBtn} default button confirmBtn cancel button cancelBtn giving up after 120
    if gave up of dialogResult then
        return ""
    end if
    return button returned of dialogResult
end run
"""


class MacOSToastService(ToastService):
    """
    macOS notification service using built-in osascript.
    Uses Notification Center banners for status updates and interactive dialogs
    for Yes/No and Add/Dismiss confirmations, passing all text via argv so
    quotes, newlines, and Unicode never need escaping.
    """

    @staticmethod
    def _parse_dialog_button(output: str, confirm_label: str) -> bool:
        return output.strip() == confirm_label

    def _send_macos_notification(
        self, title: str, body: str, *, is_error: bool = False
    ) -> None:
        sound = "Basso" if is_error else "Glass"
        try:
            subprocess.run(
                ["osascript", "-", title, body, sound],
                input=_MACOS_NOTIFY_SCRIPT.encode("utf-8"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
        except Exception as exc:  # noqa: BLE001
            self.logger.error("Failed to display macOS notification: %s", exc)

    async def _show_macos_dialog(
        self,
        title: str,
        body: str,
        confirm_label: str,
        cancel_label: str,
    ) -> bool:
        try:
            proc = await asyncio.create_subprocess_exec(
                "osascript",
                "-",
                title,
                body,
                cancel_label,
                confirm_label,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate(
                input=_MACOS_DIALOG_SCRIPT.encode("utf-8")
            )
        except Exception as exc:  # noqa: BLE001
            self.logger.error("Failed to display macOS dialog: %s", exc)
            return False

        if proc.returncode != 0:
            err_text = stderr.decode("utf-8", errors="replace").strip()
            # osascript exits non-zero (-128) when the cancel button is clicked.
            self.logger.info("macOS dialog closed/canceled (%s): %s", proc.returncode, err_text)
            return False

        return self._parse_dialog_button(
            stdout.decode("utf-8", errors="replace"),
            confirm_label,
        )

    def notify(self, title: str, body: str) -> None:
        self._send_macos_notification(title, body, is_error=False)

    def notify_active(self, cached_count: int, deck_count: int | None = None) -> None:
        body = (
            f"{cached_count} existing cards across {deck_count} deck(s) tracked."
            if deck_count is not None
            else f"{cached_count} existing cards tracked."
        )
        self._send_macos_notification("Anki Agent Active", body, is_error=False)

    def notify_duplicates_skipped(self, skipped_count: int) -> None:
        self._send_macos_notification(
            "Anki Agent",
            f"Skipped {skipped_count} duplicate card(s).",
            is_error=False,
        )

    def notify_import_cancelled(self, reason: str) -> None:
        self._send_macos_notification("Import Canceled", reason, is_error=False)

    def notify_success(self, added_count: int, batch: BatchPreview) -> None:
        deck_label = "Decks" if len(batch.unique_decks) > 1 else "Deck"
        body = (
            f"Successfully added {added_count} card(s) to Anki!\n"
            f'Preview: "{batch.first_card_preview}"\n'
            f"{deck_label}: {batch.deck_summary}"
        )
        self._send_macos_notification("Import Completed", body, is_error=False)

    def notify_error(self, message: str) -> None:
        self._send_macos_notification("Anki Agent Error", message, is_error=True)

    async def prompt_autostart_permission(self) -> bool:
        return await self._show_macos_dialog(
            title="Anki Agent",
            body=(
                "Allow Anki Agent to start automatically when you log in?\n\n"
                "You can disable it anytime in System Settings > General > Login Items."
            ),
            confirm_label="Enable",
            cancel_label="Not Now",
        )

    async def prompt_deck_suggestion(self, match: DeckMatchResult) -> bool:
        if not match.suggested_deck:
            self.notify_error(
                f'Deck "{match.requested_deck}" does not exist and no Anki decks are loaded.'
            )
            return False

        body_text = (
            f'Deck "{match.requested_deck}" does not exist in Anki.\n'
            f'Did you mean: "{match.suggested_deck}"?\n'
            "Add these cards to this deck?"
        )
        accepted = await self._show_macos_dialog(
            title="Deck Not Found",
            body=body_text,
            confirm_label="Yes",
            cancel_label="No",
        )
        if accepted:
            self.logger.info(
                "User confirmed remapping deck '%s' -> '%s'.",
                match.requested_deck,
                match.suggested_deck,
            )
            return True

        self.logger.info("Deck suggestion rejected or expired for '%s'.", match.requested_deck)
        return False

    async def prompt_batch_confirmation(
        self,
        batch: BatchPreview,
        on_confirm: Callable[[BatchPreview], Awaitable[int]],
    ) -> None:
        deck_label = "Decks" if len(batch.unique_decks) > 1 else "Deck"
        body_text = (
            f"Found {batch.new_cards_count} new card(s) (Skipped: {batch.skipped_duplicates})\n"
            f'Preview: "{batch.first_card_preview}"\n'
            f"{deck_label}: {batch.deck_summary}"
        )
        accepted = await self._show_macos_dialog(
            title="Confirm Card Import?",
            body=body_text,
            confirm_label="Add",
            cancel_label="Dismiss",
        )
        if accepted:
            added = await on_confirm(batch)
            self.notify_success(added, batch)
        else:
            self.logger.info("Batch import dismissed or expired.")


def _create_notifier() -> ToastService:
    if sys.platform == "darwin":
        return MacOSToastService()
    return ToastService()


notifier: ToastService = _create_notifier()
