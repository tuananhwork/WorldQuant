#!/usr/bin/env python3
"""Export a portable JSON snapshot of research results (candidates, metrics, harvested alphas)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

repo_root = Path(__file__).resolve().parent.parent
if str(repo_root / "src") not in sys.path:
    sys.path.insert(0, str(repo_root / "src"))

from brain_research.application.research_snapshot import (  # noqa: E402
    build_research_snapshot,
)
from brain_research.config import load_settings  # noqa: E402
from brain_research.persistence.runtime_support import (  # noqa: E402
    create_runtime_engine,
)


def _unchanged(path: Path, snapshot: dict[str, Any]) -> bool:
    """True when the file already holds the same data (ignoring the timestamp)."""
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return False
    return bool(
        {**previous, "generated_at": None} == {**snapshot, "generated_at": None}
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=repo_root / "docs" / "research_snapshots" / "latest.json",
    )
    args = parser.parse_args()
    snapshot = build_research_snapshot(create_runtime_engine(load_settings()))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if _unchanged(args.output, snapshot):
        print(f"{args.output}: unchanged {json.dumps(snapshot['totals'])}")
        return 0
    args.output.write_text(
        json.dumps(snapshot, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"{args.output}: {json.dumps(snapshot['totals'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
