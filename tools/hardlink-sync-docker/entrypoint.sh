#!/usr/bin/env bash
set -euo pipefail

# This entrypoint launches the web UI service.

PORT_ENV=${PORT:-}
if [ -z "$PORT_ENV" ]; then
  # Let the app choose a port (8196-8199 autodiscovery)
  echo "[entrypoint] No PORT provided; app will autoselect in 8196-8199"
else
  echo "[entrypoint] Using PORT=$PORT_ENV"
fi

APP_MODULE="tools.hardlink_sync_docker.app.main"

# Start via python module; the app handles port selection and logging
echo "[entrypoint] Starting service"
exec python3 -m ${APP_MODULE}
