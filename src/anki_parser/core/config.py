import os
import sys
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from .logger import logger

BASE_DIR = Path(__file__).parent


def resolve_env_file() -> Path | None:
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).parent / ".env")
        appdata_dir = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "AnkiParser"
        candidates.append(appdata_dir / ".env")

    candidates.append(BASE_DIR / ".env")
    for candidate in candidates:
        if candidate.exists():
            return candidate

    example_file = BASE_DIR / ".env.example"
    if example_file.exists():
        logger.warning(
            "\n"
            "⚠️  [WARNING]: .env file not found!\n"
            "⚠️  Falling back to template configuration (.env.example).\n"
            "⚠️  Create a .env file to override default settings.\n\n"
        )
        return example_file

    return None


class Settings(BaseSettings):
    anki_connect_url: str = Field(
        default="http://127.0.0.1:8765",
    )
    default_deck: str = Field(
        default="Default",
    )
    request_timeout: int = Field(default=5)

    model_config = SettingsConfigDict(
        env_file=resolve_env_file(), env_file_encoding="utf-8", extra="ignore"
    )


settings = Settings()
