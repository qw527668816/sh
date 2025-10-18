hardlink-sync Docker scaffold

This directory provides a container scaffold for a future "hardlink-sync" tool. It ships a minimal FastAPI web service with a scheduler, sensible Docker defaults, optional Basic Auth, and Synology-friendly volume/examples. It does not yet implement the actual hardlink logic — it exists to give you a ready-to-run structure to build upon.

What you get
- Debian-based container with bash, coreutils, findutils, util-linux, jq, attr, Python 3, pip
- FastAPI + Uvicorn, APScheduler runtime
- Non-root execution via PUID/PGID (Synology-friendly)
- Optional BASIC_AUTH protection (username:password)
- Dynamic port auto-selection from a range (PORT=auto)
- Standardized volume layout: /data/config and /data/logs in the container

Directory layout
- app/            Minimal FastAPI app with a heartbeat scheduler
- templates/      Placeholder template files
- static/         Placeholder static assets
- data/           Local dev storage (ignored by git)
- logs/           Local dev logs (ignored by git)
- Dockerfile      Container build definition
- docker-compose.yml  Compose recipe with volumes and port range mapping
- example.env     Synology-ready example configuration
- .gitignore      Ignores generated data/logs and local .env

Port behavior (auto-selection)
- The service accepts PORT and PORT_RANGE environment variables
  - PORT=auto (default) selects the first free port in PORT_RANGE (default 8000-8100)
  - Set a fixed PORT (e.g., 8085) to pin to that container port
- docker-compose publishes the entire range so whatever port the container selects is reachable
  - If you prefer a single fixed port, set PORT to a number and narrow PORT_RANGE to the same value

Quick start (Docker Compose)
1) Change into this folder:
   cd tools/hardlink-sync-docker

2) Copy and edit the example environment:
   cp example.env .env
   # Edit .env to fit your environment (timezone, auth, UID/GID, volumes)

3) Build and start:
   docker compose up -d --build

4) Open the UI:
   - If PORT=auto: check the container logs to see the selected port
   - If using the default range (8000-8100): try http://localhost:8000 first, otherwise check logs

5) Stop:
   docker compose down

Synology DSM notes
- Volumes: Point HOST_SOURCE_DIR and HOST_TARGET_DIR to shared folders under /volume1 (or /volume2, etc.)
  - Example (in .env):
    HOST_SOURCE_DIR=/volume1/hardlink-sync/source
    HOST_TARGET_DIR=/volume1/hardlink-sync/target
- Create the shared folders via Control Panel -> Shared Folder, then grant your user read/write access
- Permissions: Run the container with your Synology user's UID/GID via PUID/PGID so the container can read/write files
  - On Synology, a common default is PUID=1024, PGID=100 (users group)
  - To find your actual values, SSH into the NAS and run: id yourusername
- Same filesystem requirement: Hardlinks only work when source and target directories are on the same filesystem (same volume). Do not mount source in /volume1 and target in /volume2 if you intend to create hardlinks between them.

Overriding environment variables
- Edit .env next to docker-compose.yml (Compose auto-loads it)
- Or export variables inline when running compose:
  PORT=8080 PUID=1024 PGID=100 docker compose up -d --build
- Key variables:
  - TZ: container timezone (e.g., Asia/Shanghai)
  - PORT: number or "auto"
  - PORT_RANGE: e.g., 8000-8100
  - BASIC_AUTH: username:password (e.g., admin:changeme)
  - PUID/PGID: container runtime user and group IDs
  - CONFIG_DIR_HOST, LOGS_DIR_HOST: host directories mapped to /data/config and /data/logs
  - HOST_SOURCE_DIR, HOST_TARGET_DIR: working directories (examples for Synology)

Logs and config
- Container writes logs to /data/logs (mapped to LOGS_DIR_HOST)
- Config/data goes under /data/config (mapped to CONFIG_DIR_HOST)

Caveats
- This is a scaffold; the actual hardlink-sync logic is not implemented yet
- If you pin PORT to a single value, you may replace the port range mapping in docker-compose with a single mapping, for example:
    ports:
      - "8085:8085"

Troubleshooting
- If the service is not reachable, check the selected port in container logs:
    docker logs hardlink-sync
- Permission denied on Synology: ensure PUID/PGID match a user who has RW access to the mounted shared folders
- Hardlinks not working: verify that source and target are on the same volume and that the filesystem supports hardlinks
