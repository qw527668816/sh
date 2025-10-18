import base64
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from typing import Dict, Optional, Tuple

from .config import (
    SyncConfig,
    RuntimeState,
    get_config_dir,
    get_log_dir,
    tail_log,
    cleanup_old_logs,
)
from .scheduler import create_scheduler, BaseScheduler

APP_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = APP_ROOT.parent
SYNC_SCRIPT = str(PROJECT_ROOT / "sync.sh")
STATIC_DIR = str(APP_ROOT / "static")
TEMPLATES_DIR = str(APP_ROOT / "templates")

BASIC_AUTH_USER = os.environ.get("BASIC_AUTH_USER")
BASIC_AUTH_PASS = os.environ.get("BASIC_AUTH_PASS")


class AppState:
    def __init__(self) -> None:
        self.config = SyncConfig.load()
        self.runtime = RuntimeState()
        self.scheduler: Optional[BaseScheduler] = None
        self.port: int = 0
        self.server: Optional[HTTPServer] = None
        self.http_thread: Optional[threading.Thread] = None
        self._shutdown = threading.Event()

    def init_scheduler(self) -> None:
        def job():
            try:
                run_sync(self.config, self.runtime)
                cleanup_old_logs(get_log_dir(), self.config.log_retention_days)
            except Exception as e:
                # job errors are logged in run logs; keep silent here
                _ = e
                pass

        self.scheduler = create_scheduler(self.config.schedule_interval_minutes, job)
        self.scheduler.start()


STATE = AppState()


# ----------------------- Utility functions -----------------------

def choose_port() -> int:
    env_port = os.environ.get("PORT")
    if env_port:
        try:
            p = int(env_port)
            if p < 1 or p > 65535:
                raise ValueError
            return p
        except Exception:
            print(f"Invalid PORT env value: {env_port}", file=sys.stderr)
    for p in range(8196, 8200):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("0.0.0.0", p))
                return p
            except OSError:
                continue
    # Fallback: OS-assigned port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("0.0.0.0", 0))
        return s.getsockname()[1]


def _auth_ok(headers: Dict[str, str]) -> bool:
    if not BASIC_AUTH_USER and not BASIC_AUTH_PASS:
        return True
    auth = headers.get("Authorization")
    if not auth or not auth.startswith("Basic "):
        return False
    try:
        raw = base64.b64decode(auth.split(" ", 1)[1]).decode("utf-8")
    except Exception:
        return False
    if ":" not in raw:
        return False
    user, pw = raw.split(":", 1)
    return (user == BASIC_AUTH_USER) and (pw == BASIC_AUTH_PASS)


# ----------------------- Sync runner -----------------------

def run_sync(cfg: SyncConfig, state: RuntimeState) -> Tuple[int, str]:
    # Prevent concurrent execution in-app; the script itself should also use flock
    log_dir = get_log_dir()
    Path(log_dir).mkdir(parents=True, exist_ok=True)
    ts = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    log_file = str(Path(log_dir) / f"run-{ts}.log")

    if not state.start_run(log_file):
        return (-1, "already running")

    env = os.environ.copy()
    env["CONFIG_DIR"] = get_config_dir()
    env["CONFIG_JSON"] = os.path.join(get_config_dir(), "config.json")
    env["LOG_FILE"] = log_file
    env["DELAY_SECONDS"] = str(int(cfg.delay_seconds))

    cmd = ["/bin/bash", SYNC_SCRIPT]
    with open(log_file, "w", encoding="utf-8") as lf:
        lf.write(f"[start] {datetime.utcnow().isoformat()}Z\n")
        lf.flush()
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=lf,
                stderr=subprocess.STDOUT,
                env=env,
            )
            rc = proc.wait()
        except FileNotFoundError:
            lf.write("sync.sh not found; simulating run.\n")
            lf.flush()
            time.sleep(min(3, max(0, int(cfg.delay_seconds))))
            rc = 0
        except Exception as e:
            lf.write(f"error launching sync: {e}\n")
            lf.flush()
            rc = 1
        finally:
            lf.write(f"[end] {datetime.utcnow().isoformat()}Z rc={rc}\n")
            lf.flush()

    state.end_run(rc)
    return (rc, log_file)


# ----------------------- HTTP Server -----------------------


class Handler(SimpleHTTPRequestHandler):
    def _send_json(self, obj: dict, code: int = 200):
        data = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_text(self, text: str, code: int = 200, content_type: str = "text/plain; charset=utf-8"):
        data = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _parse_json_body(self) -> Optional[dict]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return None
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return None

    def _check_auth(self) -> bool:
        if self.path == "/healthz":
            return True
        return _auth_ok({"Authorization": self.headers.get("Authorization", "")})

    def do_GET(self):
        if not self._check_auth():
            self.send_response(401)
            self.send_header("WWW-Authenticate", "Basic realm=hardlink-sync")
            self.end_headers()
            return

        if self.path == "/healthz":
            self._send_text("ok")
            return
        if self.path == "/api/status":
            self._send_json(STATE.runtime.to_dict())
            return
        if self.path == "/api/port":
            self._send_json({"port": STATE.port})
            return
        if self.path == "/api/config":
            self._send_json({
                "config": {
                    "sources": STATE.config.sources,
                    "destination": STATE.config.destination,
                    "method": STATE.config.method,
                    "cross_device": STATE.config.cross_device,
                    "delay_seconds": STATE.config.delay_seconds,
                    "exclude_patterns": STATE.config.exclude_patterns,
                    "schedule_interval_minutes": STATE.config.schedule_interval_minutes,
                    "log_retention_days": STATE.config.log_retention_days,
                }
            })
            return
        if self.path.startswith("/api/logs"):
            lines = tail_log(STATE.runtime.last_log_file, 400)
            self._send_json({"log": lines, "log_file": STATE.runtime.last_log_file})
            return

        # Serve UI assets
        if self.path == "/" or self.path == "/index.html":
            index_path = os.path.join(TEMPLATES_DIR, "index.html")
            if not os.path.exists(index_path):
                self._send_text("UI not found", 404)
                return
            with open(index_path, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        # static files
        static_path = os.path.join(STATIC_DIR, self.path.lstrip("/"))
        if os.path.isfile(static_path):
            ctype = "text/plain; charset=utf-8"
            if static_path.endswith(".js"):
                ctype = "application/javascript; charset=utf-8"
            elif static_path.endswith(".css"):
                ctype = "text/css; charset=utf-8"
            with open(static_path, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        self._send_text("Not Found", 404)

    def do_POST(self):
        if not self._check_auth():
            self.send_response(401)
            self.send_header("WWW-Authenticate", "Basic realm=hardlink-sync")
            self.end_headers()
            return

        if self.path == "/api/run":
            rc, lf = run_sync(STATE.config, STATE.runtime)
            self._send_json({"return_code": rc, "log_file": lf})
            return
        if self.path == "/api/config":
            body = self._parse_json_body() or {}
            try:
                cfg = SyncConfig(
                    sources=body.get("sources", []),
                    destination=body.get("destination", ""),
                    method=body.get("method", "hardlink"),
                    cross_device=bool(body.get("cross_device", False)),
                    delay_seconds=int(body.get("delay_seconds", 0)),
                    exclude_patterns=body.get("exclude_patterns", []),
                    schedule_interval_minutes=int(body.get("schedule_interval_minutes", 60)),
                    log_retention_days=int(body.get("log_retention_days", 7)),
                )
                cfg.validate()
                cfg.save()
                # Update state
                STATE.config = cfg
                # Update scheduler if interval changed
                if STATE.scheduler:
                    STATE.scheduler.update_interval_minutes(cfg.schedule_interval_minutes)
                self._send_json({"ok": True})
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, 400)
            return
        if self.path == "/api/schedule":
            body = self._parse_json_body() or {}
            try:
                minutes = int(body.get("schedule_interval_minutes", STATE.config.schedule_interval_minutes))
                STATE.config.schedule_interval_minutes = minutes
                STATE.config.save()
                if STATE.scheduler:
                    STATE.scheduler.update_interval_minutes(minutes)
                self._send_json({"ok": True, "schedule_interval_minutes": minutes})
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, 400)
            return
        if self.path == "/api/retention":
            body = self._parse_json_body() or {}
            try:
                days = int(body.get("log_retention_days", STATE.config.log_retention_days))
                STATE.config.log_retention_days = days
                STATE.config.save()
                removed = cleanup_old_logs(get_log_dir(), days)
                self._send_json({"ok": True, "log_retention_days": days, "removed": removed})
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, 400)
            return

        self._send_text("Not Found", 404)


# ----------------------- Startup/shutdown -----------------------

def start_http_server(port: int) -> HTTPServer:
    server = HTTPServer(("0.0.0.0", port), Handler)
    return server


def run_server_forever(server: HTTPServer):
    def _handle_sigterm(signum, frame):
        try:
            server.shutdown()
        except Exception:
            pass

    try:
        signal.signal(signal.SIGTERM, _handle_sigterm)
    except Exception:
        pass
    server.serve_forever(poll_interval=0.5)


def main() -> int:
    # Ensure directories
    Path(get_config_dir()).mkdir(parents=True, exist_ok=True)
    Path(get_log_dir()).mkdir(parents=True, exist_ok=True)

    # Initialize scheduler
    STATE.init_scheduler()

    # Choose port
    preferred = os.environ.get("PORT")
    if preferred:
        try:
            STATE.port = int(preferred)
        except Exception:
            STATE.port = 0
    else:
        STATE.port = choose_port()
    print(f"Selected port: {STATE.port}")
    sys.stdout.flush()

    # Start HTTP server (fallback to auto if binding fails)
    try:
        STATE.server = start_http_server(STATE.port)
    except OSError:
        # try within 8196-8199
        bound = False
        for p in range(8196, 8200):
            try:
                STATE.server = start_http_server(p)
                STATE.port = p
                bound = True
                break
            except OSError:
                continue
        if not bound:
            # last resort: ephemeral port
            STATE.server = start_http_server(0)
            # server.server_port will have actual port
            STATE.port = STATE.server.server_port
            print(f"Rebound to port: {STATE.port}")
            sys.stdout.flush()
    try:
        run_server_forever(STATE.server)
    except KeyboardInterrupt:
        pass
    finally:
        if STATE.scheduler:
            STATE.scheduler.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
