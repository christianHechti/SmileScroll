"""Strukturiertes Logging: lesbar auf dem Terminal, vollstaendig in run.log."""

from __future__ import annotations

import logging
from pathlib import Path

import structlog
from rich.console import Console

console = Console(stderr=True)
_configured = False


def setup(verbose: bool = False, log_file: Path | None = None) -> None:
    global _configured

    processors: list = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="%H:%M:%S"),
        structlog.dev.ConsoleRenderer(colors=console.is_terminal),
    ]
    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.DEBUG if verbose else logging.INFO
        ),
        logger_factory=structlog.PrintLoggerFactory(file=console.file),
        cache_logger_on_first_use=False,
    )

    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(log_file, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
        root = logging.getLogger("shorts.file")
        root.handlers = [handler]
        root.setLevel(logging.DEBUG)
        root.propagate = False

    _configured = True


def get(name: str = "shorts"):
    if not _configured:
        setup()
    return structlog.get_logger(name)


def to_file(message: str) -> None:
    """Zusaetzlich in run.log, falls eingerichtet."""
    logging.getLogger("shorts.file").info(message)
