"""Shared FastAPI dependencies."""

from __future__ import annotations

from pathlib import Path

from fastapi import Request

from brain_research.config import Settings


def get_settings(request: Request) -> Settings:
    """Runtime settings bound to the app by ``create_app``."""
    settings: Settings = request.app.state.settings
    return settings


# HTML Dashboard Template Path
UI_DIST_DIR = Path(__file__).parent.parent / "ui_dist"
DASHBOARD_HTML_PATH = (
    UI_DIST_DIR / "index.html"
    if (UI_DIST_DIR / "index.html").exists()
    else Path(__file__).parent.parent / "ui" / "index.html"
)
