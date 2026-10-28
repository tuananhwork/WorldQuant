#!/usr/bin/env bash
# Start (or check) the local Langfuse stack from docker-compose.langfuse.yml.
#
#   scripts/langfuse_local.sh up      # start dockerd if needed, compose up, wait for health
#   scripts/langfuse_local.sh pull    # only pull the images (warm cache, e.g. in a setup script)
#   scripts/langfuse_local.sh status  # health + container states
#   scripts/langfuse_local.sh down    # stop the stack (volumes are kept)
#
# Idempotent: running `up` on a healthy stack only re-checks health.
# The project keys come from LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY when set
# (they seed the Langfuse project on first start), else the compose defaults.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE=(docker compose -f "$ROOT/docker-compose.langfuse.yml")
HEALTH_URL="${LANGFUSE_HOST:-http://127.0.0.1:3000}/api/public/health"
LOG_DIR="$ROOT/.local"

ensure_docker() {
  if docker info >/dev/null 2>&1; then
    return 0
  fi
  if ! command -v dockerd >/dev/null 2>&1; then
    echo "docker daemon is not running and dockerd is not installed" >&2
    return 1
  fi
  mkdir -p "$LOG_DIR"
  echo "starting dockerd (log: $LOG_DIR/dockerd.log)"
  nohup dockerd >"$LOG_DIR/dockerd.log" 2>&1 &
  # A restart can wait on the previous containerd to exit; allow up to 3 min.
  for _ in $(seq 1 90); do
    docker info >/dev/null 2>&1 && return 0
    sleep 2
  done
  echo "dockerd did not become ready; see $LOG_DIR/dockerd.log" >&2
  return 1
}

wait_healthy() {
  for _ in $(seq 1 60); do
    if curl -fsS "$HEALTH_URL" >/dev/null 2>&1; then
      echo "langfuse healthy: $(curl -fsS "$HEALTH_URL")"
      return 0
    fi
    sleep 5
  done
  echo "langfuse did not become healthy at $HEALTH_URL" >&2
  "${COMPOSE[@]}" ps >&2 || true
  return 1
}

case "${1:-up}" in
  up)
    ensure_docker
    "${COMPOSE[@]}" up -d --quiet-pull
    wait_healthy
    ;;
  pull)
    ensure_docker
    "${COMPOSE[@]}" pull --quiet
    ;;
  status)
    curl -fsS "$HEALTH_URL" || echo "langfuse not reachable at $HEALTH_URL"
    echo
    "${COMPOSE[@]}" ps --format '{{.Service}}: {{.Status}}' 2>/dev/null || true
    ;;
  down)
    "${COMPOSE[@]}" down
    ;;
  *)
    echo "usage: $0 [up|pull|status|down]" >&2
    exit 2
    ;;
esac
