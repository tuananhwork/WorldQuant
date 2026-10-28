#!/usr/bin/env bash
# Periodically commit source changes and push the current branch (cloud sessions are ephemeral).
# Usage: scripts/autosave_push.sh [--once] [interval_seconds]   (default interval: 600)
set -uo pipefail

ONCE=0
if [[ "${1:-}" == "--once" ]]; then ONCE=1; shift; fi
INTERVAL="${1:-600}"
PATHS=(src tests docs scripts migrations main.py pyproject.toml uv.lock)

cd "$(git rev-parse --show-toplevel)"

log() { printf '%s autosave: %s\n' "$(date +%H:%M:%S)" "$*"; }

push_with_retry() {
  local branch delay
  branch="$(git rev-parse --abbrev-ref HEAD)"
  for delay in 2 4 8 16; do
    if git push -u origin "$branch" >/dev/null 2>&1; then
      log "pushed $branch at $(git rev-parse --short HEAD)"
      return 0
    fi
    sleep "$delay"
  done
  log "push failed for $branch (will retry next cycle)"
  return 1
}

cycle() {
  if [[ -d .git/rebase-merge || -d .git/rebase-apply || -f .git/MERGE_HEAD ]]; then
    log "rebase/merge in progress; skipping"
    return
  fi
  # The research database is git-ignored; keep a portable copy of its results in the repo.
  uv run python scripts/export_research_snapshot.py >/dev/null 2>&1 || log "research snapshot export failed"
  git add -- "${PATHS[@]}" 2>/dev/null
  if ! git diff --cached --quiet; then
    if uv run python -m compileall -q src main.py >/dev/null 2>&1; then
      # [skip ci]: autosaves are mostly research-snapshot churn; CI runs on deliberate commits.
      git commit -q -m "wip: autosave $(date -u +%Y-%m-%dT%H:%MZ) [skip ci]" -m "Claude-Session: https://claude.ai/code/session_01UooBCJwDWRofvnQAtSDU7f"
      log "committed $(git rev-parse --short HEAD)"
    else
      git reset -q
      log "syntax error in staged sources; commit skipped"
    fi
  fi
  if [[ -n "$(git rev-list '@{u}..HEAD' 2>/dev/null)" ]] || ! git rev-parse '@{u}' >/dev/null 2>&1; then
    push_with_retry
  fi
}

while true; do
  cycle
  [[ "$ONCE" -eq 1 ]] && break
  sleep "$INTERVAL"
done
