"""Official dataset-linked research literature (titles only) for research-idea prompts.

``data/research_papers/dataset_research_papers.json`` lists the WorldQuant research papers
attached to each dataset. Only paper *titles* reach the LLM, grouped by dataset category:
they name economic mechanisms, never formulas (LLM_PROMPT_RULES principle 2).
"""

from __future__ import annotations

import json
import logging
import re
import threading
from pathlib import Path

__all__ = ["dataset_literature"]

logger = logging.getLogger(__name__)

_RELATIVE_PATH = Path("research_papers") / "dataset_research_papers.json"
_TITLE_PREFIX = re.compile(r"^\s*Research Paper\s+\d+\s*:\s*", re.IGNORECASE)
_MAX_TITLES_PER_CATEGORY = 5
_cache: dict[Path, dict[str, list[str]]] = {}
_lock = threading.Lock()  # research lanes are threads (CODEBASE_DESIGN_RULES C6)


def _load(path: Path) -> dict[str, list[str]]:
    try:
        records = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        logger.debug("No dataset research literature at %s", path, exc_info=True)
        return {}
    out: dict[str, list[str]] = {}
    for record in records if isinstance(records, list) else []:
        category = record.get("category") if isinstance(record, dict) else None
        name = category.get("name") if isinstance(category, dict) else None
        if not name:
            continue
        titles = out.setdefault(str(name).upper(), [])
        for paper in record.get("papers") or []:
            title = _TITLE_PREFIX.sub("", str((paper or {}).get("title") or "")).strip()
            if title and title not in titles:
                titles.append(title)
    return {
        cat: titles[:_MAX_TITLES_PER_CATEGORY] for cat, titles in out.items() if titles
    }


def dataset_literature(
    artifact_root: Path, categories: list[str]
) -> dict[str, list[str]]:
    """Paper titles per catalog category (upper-case keys), for ``categories`` only."""
    path = (artifact_root / _RELATIVE_PATH).resolve()
    with _lock:
        if path not in _cache:
            _cache[path] = _load(path)
        by_category = _cache[path]
    wanted = {c.upper().replace("_", " ") for c in categories}
    return {cat: titles for cat, titles in by_category.items() if cat in wanted}
