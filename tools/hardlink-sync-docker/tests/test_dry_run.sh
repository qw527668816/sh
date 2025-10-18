#!/usr/bin/env bash
set -Eeuo pipefail

echo "Running test_dry_run.sh"

TMPROOT=$(mktemp -d)
SRC1="$TMPROOT/src1"
SRC2="$TMPROOT/src2"
DEST="$TMPROOT/dest"
LOGS="$TMPROOT/logs"
mkdir -p "$SRC1" "$SRC2" "$DEST" "$LOGS"

echo "alpha" >"$SRC1/a.txt"
echo "beta" >"$SRC1/b.tmp"
mkdir -p "$SRC2/sub"
echo "gamma" >"$SRC2/sub/c.txt"

CFG="$TMPROOT/cfg.json"
cat >"$CFG" <<JSON
{
  "sources": ["$SRC1", "$SRC2"],
  "destination": "$DEST",
  "method": "hardlink",
  "cross_device_policy": "skip",
  "excludes": ["*.tmp"],
  "delay_minutes": 0,
  "same_filesystem": true,
  "cleanup_enabled": true,
  "log_retention_enabled": false
}
JSON

# dry run should not create any synced files in destination (manifest may exist)
LOG_DIR="$LOGS" bash "$(dirname "$0")/../sync.sh" --config "$CFG" --dry-run >"$TMPROOT/out.txt" 2>&1

if [[ -e "$DEST/a.txt" ]] || [[ -e "$DEST/sub/c.txt" ]]; then
  echo "Expected no synced files to be created in dry-run, but found some." >&2
  exit 1
fi

echo "test_dry_run.sh OK"
