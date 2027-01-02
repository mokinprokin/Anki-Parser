from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR_NAME = "AnkiParser"


def get_app_data_dir() -> Path:
    """Return the platform-standard per-user application data directory."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / APP_DIR_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_DIR_NAME
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return base / APP_DIR_NAME


def get_log_dir() -> Path:
    """Return the platform-standard per-user log directory."""
    if sys.platform == "win32":
        return get_app_data_dir()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Logs" / APP_DIR_NAME
    xdg = os.environ.get("XDG_STATE_HOME")
    base = Path(xdg) if xdg else Path.home() / ".local" / "state"
    return base / APP_DIR_NAME


def resolve_asset_path(filename: str) -> Path:
    """Resolve asset paths cleanly both in source mode and PyInstaller frozen builds."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "assets" / filename
    return Path(__file__).resolve().parent.parent.parent.parent / "assets" / filename
