#!/usr/bin/env bash
set -euo pipefail

# Defaults
export TZ="${TZ:-UTC}"
PUID=${PUID:-1000}
PGID=${PGID:-1000}
APP_USER=${APP_USER:-app}
APP_GROUP=${APP_GROUP:-app}
CONFIG_DIR=${CONFIG_DIR:-/data/config}
LOG_DIR=${LOG_DIR:-/data/logs}
PORT=${PORT:-auto}
PORT_RANGE=${PORT_RANGE:-8000-8100}

# Create/modify group
if getent group "$APP_GROUP" >/dev/null 2>&1; then
  existing_gid=$(getent group "$APP_GROUP" | cut -d: -f3)
  if [ "$existing_gid" != "$PGID" ]; then
    groupmod -o -g "$PGID" "$APP_GROUP"
  fi
else
  # If another group already has the desired PGID, reuse it
  if getent group "$PGID" >/dev/null 2>&1; then
    APP_GROUP=$(getent group "$PGID" | cut -d: -f1)
  else
    groupadd -o -g "$PGID" "$APP_GROUP"
  fi
fi

# Create/modify user
if id -u "$APP_USER" >/dev/null 2>&1; then
  existing_uid=$(id -u "$APP_USER")
  existing_gid=$(id -g "$APP_USER")
  if [ "$existing_uid" != "$PUID" ]; then
    usermod -o -u "$PUID" "$APP_USER"
  fi
  if [ "$existing_gid" != "$PGID" ]; then
    usermod -g "$PGID" "$APP_USER"
  fi
else
  useradd -m -o -u "$PUID" -g "$PGID" -s /bin/bash "$APP_USER"
fi

# Ensure runtime directories exist and are owned by the app user
mkdir -p "$CONFIG_DIR" "$LOG_DIR"
chown -R "$APP_USER":"$APP_GROUP" "$CONFIG_DIR" "$LOG_DIR" /app || true

# Find a port if needed
choose_port() {
  if [[ "${PORT,,}" == "auto" || "$PORT" == "0" || -z "$PORT" ]]; then
    IFS='-' read -r START END <<< "$PORT_RANGE"
    python3 - "$START" "$END" <<'PY'
import socket, sys
start = int(sys.argv[1])
end = int(sys.argv[2])
for p in range(start, end + 1):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("0.0.0.0", p))
        except OSError:
            continue
        else:
            print(p)
            sys.exit(0)
print(start)
PY
  else
    echo "$PORT"
  fi
}

APP_PORT=$(choose_port)
export APP_PORT

echo "[hardlink-sync] Starting server on port ${APP_PORT} (TZ=${TZ})"
if [[ -n "${BASIC_AUTH:-}" ]]; then
  echo "[hardlink-sync] BASIC_AUTH is enabled"
fi

# Launch as non-root
exec gosu "$APP_USER":"$APP_GROUP" uvicorn app.main:app --host 0.0.0.0 --port "$APP_PORT" --workers 1
