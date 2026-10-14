#!/usr/bin/env python3
"""CLI utility to manage, validate, and synchronize the ADR Decision Timeline index.

Usage:
    uv run python scripts/sync_decisions.py --next-id
    uv run python scripts/sync_decisions.py --add docs/decisions/<id>-<slug>.md
    uv run python scripts/sync_decisions.py --reindex
    uv run python scripts/sync_decisions.py --check
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

DECISIONS_DIR = Path("docs/decisions")
README_PATH = DECISIONS_DIR / "README.md"

TABLE_HEADER = """## Bảng Timeline Quyết định (Decision Timeline)

| Ngày | Mã / Quyết định | Trạng thái | Tóm tắt nội dung | Phạm vi / Tác động |
|---|---|---|---|---|"""

ROW_PATTERN = re.compile(
    r"^\|\s*\*\*([^\*]+)\*\*\s*\|\s*\[`([^`]+)`\]\([^\)]+\)\s*\|\s*\*\*([^\*]+)\*\*\s*\|\s*([^\|]+)\|\s*([^\|]+)\|$"
)


def get_all_decision_files() -> list[tuple[int, Path]]:
    """Scan docs/decisions/ for markdown files matching numeric prefix <id>-<slug>.md."""
    files: list[tuple[int, Path]] = []
    if not DECISIONS_DIR.exists():
        return files

    for p in DECISIONS_DIR.glob("*.md"):
        if p.name == "README.md":
            continue
        m = re.match(r"^(\d+)-", p.name)
        if m:
            files.append((int(m.group(1)), p))

    files.sort(key=lambda x: x[0])
    return files


def parse_metadata_from_file(file_path: Path) -> dict[str, str]:
    """Extract standard metadata fields from an ADR markdown file."""
    content = file_path.read_text(encoding="utf-8", errors="ignore")

    date_m = re.search(r"\*\*Ngày cập nhật:\*\*\s*(\d{4}-\d{2}-\d{2})", content)
    status_m = re.search(r"\*\*Trạng thái:\*\*\s*([A-Za-z]+)", content)
    goal_m = re.search(r"\*\*Mục tiêu:\*\*\s*([^\n]+)", content)
    scope_m = re.search(r"\*\*Phạm vi tác động:\*\*\s*([^\n]+)", content)

    # Fallback to title if goal is missing
    title_m = re.search(r"^#\s+Quyết định Kiến trúc\s+\d+:\s*([^\n]+)", content, re.M)

    date = date_m.group(1).strip() if date_m else "2026-10-14"
    status = status_m.group(1).strip().upper() if status_m else "ACTIVE"

    if goal_m and goal_m.group(1).strip():
        summary = goal_m.group(1).strip()
    elif title_m and title_m.group(1).strip():
        summary = title_m.group(1).strip()
    else:
        summary = file_path.stem.replace("-", " ")

    scope = scope_m.group(1).strip() if scope_m else "Core"
    # Clean scope if it starts with markdown bullets
    scope = re.sub(r"^[-*]\s*", "", scope).strip()

    return {
        "date": date,
        "file": file_path.name,
        "status": status,
        "summary": summary,
        "scope": scope,
    }


def parse_existing_table_rows() -> dict[int, dict[str, str]]:
    """Parse existing entries in docs/decisions/README.md to preserve curated summaries."""
    if not README_PATH.exists():
        return {}

    readme_content = README_PATH.read_text(encoding="utf-8")
    rows: dict[int, dict[str, str]] = {}

    for line in readme_content.splitlines():
        m = ROW_PATTERN.match(line.strip())
        if m:
            filename = m.group(2).strip()
            id_m = re.match(r"^(\d+)", filename)
            if id_m:
                num_id = int(id_m.group(1))
                rows[num_id] = {
                    "date": m.group(1).strip(),
                    "file": filename,
                    "status": m.group(3).strip(),
                    "summary": m.group(4).strip(),
                    "scope": m.group(5).strip(),
                }
    return rows


def format_table_row(entry: dict[str, str]) -> str:
    """Format an entry into a standard Markdown table row."""
    filename = entry["file"]
    return f"| **{entry['date']}** | [`{filename}`]({filename}) | **{entry['status']}** | {entry['summary']} | {entry['scope']} |"


def get_next_id() -> int:
    """Return max(existing_id) + 1."""
    files = get_all_decision_files()
    if not files:
        return 1
    return files[-1][0] + 1


def reindex_all() -> int:
    """Rebuild docs/decisions/README.md strictly sorted in ascending order of ID."""
    files = get_all_decision_files()
    if not files:
        print("[ERROR] No decision files found in docs/decisions/", file=sys.stderr)
        return 1

    existing_rows = parse_existing_table_rows()
    combined_rows: dict[int, dict[str, str]] = {}

    for num_id, file_path in files:
        if num_id in existing_rows and existing_rows[num_id]["file"] == file_path.name:
            # Preserve existing curated summary
            row = existing_rows[num_id]
        else:
            # Parse newly added file
            row = parse_metadata_from_file(file_path)
        combined_rows[num_id] = row

    sorted_ids = sorted(combined_rows.keys())
    new_table_lines = [TABLE_HEADER]
    for nid in sorted_ids:
        new_table_lines.append(format_table_row(combined_rows[nid]))

    new_table_block = "\n".join(new_table_lines)

    readme_content = README_PATH.read_text(encoding="utf-8")

    # Match everything between the table header and the trailing separator
    header_idx = readme_content.find("## Bảng Timeline Quyết định (Decision Timeline)")
    footer_idx = readme_content.find("\n---\n\n## Hướng dẫn cho AI Agent & Developer")

    if header_idx == -1 or footer_idx == -1:
        # Fallback to general separator
        footer_idx = readme_content.find("\n---\n")

    if header_idx == -1 or footer_idx == -1:
        print("[ERROR] Could not identify table boundaries in docs/decisions/README.md", file=sys.stderr)
        return 1

    before_table = readme_content[:header_idx].strip()
    after_table = readme_content[footer_idx:].strip()

    # Update top date to today
    max_date = combined_rows[sorted_ids[-1]]["date"]
    before_table = re.sub(r"\*\*Ngày cập nhật:\*\*\s*\d{4}-\d{2}-\d{2}", f"**Ngày cập nhật:** {max_date}", before_table)

    updated_readme = f"{before_table}\n\n---\n\n{new_table_block}\n\n---\n\n{after_table}\n"
    README_PATH.write_text(updated_readme, encoding="utf-8")

    print(f"✅ Successfully reindexed {len(sorted_ids)} ADRs in ascending order (IDs: {sorted_ids[0]} -> {sorted_ids[-1]}).")
    return 0


def add_decision(file_path_str: str) -> int:
    """Parse a single decision file and insert it into docs/decisions/README.md in ascending order."""
    file_path = Path(file_path_str)
    if not file_path.exists():
        print(f"[ERROR] File not found: {file_path}", file=sys.stderr)
        return 1

    m = re.match(r"^(\d+)-", file_path.name)
    if not m:
        print(f"[ERROR] Invalid decision filename '{file_path.name}'. Must start with <id>-", file=sys.stderr)
        return 1

    num_id = int(m.group(1))
    print(f"Adding Decision {num_id} ({file_path.name}) to index...")
    # Reindexing automatically picks up the new file and places it at the exact sorted position
    return reindex_all()


def check_index() -> int:
    """Verify that docs/decisions/README.md is strictly sorted ascending with all files present."""
    files = get_all_decision_files()
    existing_rows = parse_existing_table_rows()

    file_ids = [fid for fid, _ in files]
    readme_ids = list(existing_rows.keys())

    # Check ascending order
    if readme_ids != sorted(readme_ids):
        print("❌ [CHECK FAILED] Decision Timeline table in README.md is NOT in ascending order!", file=sys.stderr)
        return 1

    # Check completeness
    missing = set(file_ids) - set(readme_ids)
    if missing:
        print(f"❌ [CHECK FAILED] Found {len(missing)} files missing from README.md: {sorted(missing)}", file=sys.stderr)
        return 1

    print(f"✅ [CHECK PASSED] All {len(file_ids)} decision files are present and strictly sorted ascending.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Synchronize and manage the ADR Decision Timeline index.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--next-id", action="store_true", help="Print the next sequential integer ADR ID.")
    group.add_argument("--add", metavar="PATH", type=str, help="Parse and add an ADR markdown file to README.md.")
    group.add_argument("--reindex", action="store_true", help="Reindex and sort all ADRs in ascending order.")
    group.add_argument("--check", action="store_true", help="Verify that the index is strictly sorted and complete.")

    args = parser.parse_args()

    if args.next_id:
        print(get_next_id())
        return 0
    elif args.add:
        return add_decision(args.add)
    elif args.reindex:
        return reindex_all()
    elif args.check:
        return check_index()

    return 0


if __name__ == "__main__":
    sys.exit(main())
