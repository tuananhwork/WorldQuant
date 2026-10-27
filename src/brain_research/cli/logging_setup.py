"""Console logging for CLI commands: one progress line per node event, quiet otherwise."""

from __future__ import annotations

import logging
import os
import sys

from brain_research.domain.run_events import PROGRESS_LOGGER_NAME

__all__ = ["PROGRESS_LOGGER_NAME", "configure_cli_logging"]

_PROGRESS_FORMAT = "%(asctime)s %(message)s"


def configure_cli_logging() -> None:
    """Route progress lines to stderr; RESEARCH_PROGRESS_LOG=off silences them.

    Warnings from other loggers keep Python's default behavior. Model-loading progress bars
    are disabled because they rewrite one stderr line hundreds of times per run.
    """
    os.environ.setdefault("TQDM_DISABLE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    progress = logging.getLogger(PROGRESS_LOGGER_NAME)
    progress.propagate = False
    if os.getenv("RESEARCH_PROGRESS_LOG", "on").strip().lower() in {
        "off",
        "0",
        "false",
    }:
        progress.setLevel(logging.WARNING)
        return
    progress.setLevel(logging.INFO)
    if not progress.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter(_PROGRESS_FORMAT, datefmt="%H:%M:%S"))
        progress.addHandler(handler)
