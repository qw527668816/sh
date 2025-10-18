#!/usr/bin/env bash
set -Eeuo pipefail

echo "Running test_cross_device_policy.sh"

TMPROOT=$(mktemp -d)
SRC="$TMPROOT/src"
DEST="$TMPROOT/dest"
LOGS="$TMPROOT/logs"
mkdir -p "$SRC" "$DEST" "$LOGS"

echo "alpha" >"$SRC/file1.txt"

CFG="$TMPROOT/cfg.json"
cat >"$CFG" <<JSON
{
  "sources": ["$SRC"],
  "destination": "$DEST",
  "method": "hardlink",
  "cross_device_policy": "fallback_copy",
  "delay_minutes": 0,
  "same_filesystem": true,
  "cleanup_enabled": false,
  "log_retention_enabled": false
}
JSON

# Force cross-device to simulate policy
out=$(FORCE_CROSS_DEVICE=1 LOG_DIR="$LOGS" bash "$(dirname "$0")/../sync.sh" --config "$CFG" --dry-run)

echo "$out" | grep -q "fallback to copy_preserve" || {
  echo "Expected fallback to copy_preserve message when forcing cross-device" >&2
  echo "$out" >&2
  exit 1
}

echo "test_cross_device_policy.sh OK"
