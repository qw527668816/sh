#!/usr/bin/env bash
set -euo pipefail

LOCK_FILE="/tmp/hardlink-sync.lock"
exec 200>"${LOCK_FILE}"
if ! flock -n 200; then
  echo "Another sync is running via flock; exiting" >&2
  exit 2
fi

CONFIG_JSON="${CONFIG_JSON:-/data/config/config.json}"
LOG_FILE="${LOG_FILE:-/data/logs/hardlink-sync/run-$(date -u +%Y%m%d-%H%M%S).log}"
DELAY_SECONDS="${DELAY_SECONDS:-0}"

# Minimal stub that prints the config for visibility and simulates work
{
  echo "[sync.sh] using config: $CONFIG_JSON"
  if [ -f "$CONFIG_JSON" ]; then
    echo "[sync.sh] config contents:"
    cat "$CONFIG_JSON"
  else
    echo "[sync.sh] config file not found"
  fi
  echo "[sync.sh] delay: ${DELAY_SECONDS}s"
  if [ "$DELAY_SECONDS" -gt 0 ]; then
    sleep "$DELAY_SECONDS"
  fi
  echo "[sync.sh] done"
} >>"$LOG_FILE" 2>&1

exit 0
