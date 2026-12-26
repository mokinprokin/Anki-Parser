import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path


def _build_file_handler(formatter: logging.Formatter) -> logging.Handler | None:
    """Create a best-effort rotating file handler so pythonw.exe crashes are diagnosable."""
    try:
        base_dir = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "AnkiParser"
        base_dir.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            base_dir / "worker.log",
            maxBytes=1_000_000,
            backupCount=2,
            encoding="utf-8",
        )
        handler.setFormatter(formatter)
        return handler
    except OSError:
        return None


def setup_logger(name: str = "anki_parser") -> logging.Logger:
    """
    Configure and return a centralized application logger.

    Streams strictly to sys.stderr (when available) to avoid polluting sys.stdout,
    which is reserved exclusively for the MCP JSON-RPC protocol. Also logs to a
    rotating file so silent pythonw.exe background crashes leave diagnostics.
    """
    logger = logging.getLogger(name)
    logger.setLevel(logging.DEBUG)

    if not logger.handlers:
        formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        if sys.stderr is not None:
            stream_handler = logging.StreamHandler(sys.stderr)
            stream_handler.setFormatter(formatter)
            logger.addHandler(stream_handler)

        file_handler = _build_file_handler(formatter)
        if file_handler is not None:
            logger.addHandler(file_handler)

    return logger


logger = setup_logger()
