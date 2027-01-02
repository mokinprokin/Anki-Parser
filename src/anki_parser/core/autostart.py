from __future__ import annotations

import os
import plistlib
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from .logger import logger
from .paths import get_app_data_dir, get_log_dir

if TYPE_CHECKING:
    from .toast import ToastService

MACOS_LAUNCH_AGENT_LABEL = "com.ankiparser.agent"
MACOS_PROMPT_MARKER = ".autostart_prompted"


def get_macos_launch_agent_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{MACOS_LAUNCH_AGENT_LABEL}.plist"


def build_macos_launch_agent_plist(
    program_arguments: Sequence[str],
    working_directory: Path | None = None,
) -> bytes:
    """Build a valid macOS LaunchAgent plist payload."""
    log_dir = get_log_dir()
    payload: dict[str, object] = {
        "Label": MACOS_LAUNCH_AGENT_LABEL,
        "ProgramArguments": [str(arg) for arg in program_arguments],
        "RunAtLoad": True,
        "KeepAlive": False,
        "LimitLoadToSessionType": "Aqua",
        "StandardOutPath": str(log_dir / "launchd.out.log"),
        "StandardErrorPath": str(log_dir / "launchd.err.log"),
    }
    if working_directory is not None:
        payload["WorkingDirectory"] = str(working_directory)
    return plistlib.dumps(payload, fmt=plistlib.FMT_XML, sort_keys=True)


def _current_launch_command() -> tuple[list[str], Path | None]:
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        return [str(exe)], exe.parent
    src_dir = Path(__file__).resolve().parent.parent.parent
    return [str(Path(sys.executable).resolve()), "-m", "anki_parser.worker"], src_dir


def is_macos_autostart_enabled() -> bool:
    return get_macos_launch_agent_path().exists()


def _run_launchctl(*args: str) -> bool:
    try:
        result = subprocess.run(
            ["launchctl", *args],
            check=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return result.returncode == 0
    except OSError as exc:
        logger.warning("Failed to run launchctl %s: %s", args, exc)
        return False


def enable_macos_autostart(
    program_arguments: Sequence[str] | None = None,
    working_directory: Path | None = None,
    *,
    load_now: bool = False,
) -> Path:
    """Write the macOS LaunchAgent plist and register it with launchd."""
    if program_arguments is None:
        program_arguments, default_cwd = _current_launch_command()
        if working_directory is None:
            working_directory = default_cwd

    plist_path = get_macos_launch_agent_path()
    plist_path.parent.mkdir(parents=True, exist_ok=True)
    get_log_dir().mkdir(parents=True, exist_ok=True)

    plist_bytes = build_macos_launch_agent_plist(
        program_arguments=program_arguments,
        working_directory=working_directory,
    )
    plist_path.write_bytes(plist_bytes)
    logger.info("Registered macOS LaunchAgent at: %s", plist_path)

    if sys.platform == "darwin" and load_now:
        uid = os.getuid() if hasattr(os, "getuid") else 0
        domain = f"gui/{uid}"
        _run_launchctl("bootout", domain, str(plist_path))
        if not _run_launchctl("bootstrap", domain, str(plist_path)):
            _run_launchctl("load", "-w", str(plist_path))

    return plist_path


def disable_macos_autostart() -> None:
    """Unload and remove the macOS LaunchAgent plist if present."""
    plist_path = get_macos_launch_agent_path()
    if sys.platform == "darwin" and plist_path.exists():
        uid = os.getuid() if hasattr(os, "getuid") else 0
        domain = f"gui/{uid}"
        if not _run_launchctl("bootout", domain, str(plist_path)):
            _run_launchctl("unload", "-w", str(plist_path))
    if plist_path.exists():
        plist_path.unlink(missing_ok=True)
        logger.info("Removed macOS LaunchAgent: %s", plist_path)


def _get_prompt_marker_path() -> Path:
    return get_app_data_dir() / MACOS_PROMPT_MARKER


async def maybe_prompt_macos_autostart(notifier: ToastService) -> None:
    """
    On first launch of the frozen macOS app bundle, ask the user once for
    explicit permission before adding Anki Agent to Login Items (LaunchAgent).
    """
    if sys.platform != "darwin" or not getattr(sys, "frozen", False):
        return
    if is_macos_autostart_enabled():
        return

    marker = _get_prompt_marker_path()
    if marker.exists():
        return

    accepted = await notifier.prompt_autostart_permission()
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("enabled\n" if accepted else "declined\n", encoding="utf-8")
    except OSError as exc:
        logger.warning("Failed to record autostart prompt marker: %s", exc)

    if accepted:
        try:
            enable_macos_autostart(load_now=False)
            notifier.notify(
                "Autostart Enabled",
                "Anki Agent will start automatically when you log in.",
            )
        except OSError as exc:
            logger.error("Failed to enable macOS autostart: %s", exc)
            notifier.notify_error(f"Could not enable autostart: {exc}")
