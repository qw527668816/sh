import os
import logging
import secrets
from datetime import datetime
from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.responses import JSONResponse, HTMLResponse
from apscheduler.schedulers.background import BackgroundScheduler

APP_NAME = "hardlink-sync"
APP_VERSION = os.getenv("APP_VERSION", "0.1.0")
LOG_DIR = os.getenv("LOG_DIR", "/data/logs")
CONFIG_DIR = os.getenv("CONFIG_DIR", "/data/config")
APP_PORT = int(os.getenv("APP_PORT", os.getenv("PORT", "8000")))
BASIC_AUTH_RAW = os.getenv("BASIC_AUTH", "")

# Logging setup
os.makedirs(LOG_DIR, exist_ok=True)
log_path = os.path.join(LOG_DIR, "app.log")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(log_path, encoding="utf-8"),
    ],
)
logger = logging.getLogger(APP_NAME)

app = FastAPI(title=APP_NAME, version=APP_VERSION)
security = HTTPBasic()

_expected_user = None
_expected_pass = None
if BASIC_AUTH_RAW:
    if ":" in BASIC_AUTH_RAW:
        _expected_user, _expected_pass = BASIC_AUTH_RAW.split(":", 1)
    else:
        # If malformed, disable it but warn
        logger.warning("BASIC_AUTH is malformed; expected format 'user:pass'. Ignoring.")
        _expected_user = _expected_pass = None


def require_auth(credentials: HTTPBasicCredentials = Depends(security)):
    if _expected_user is None:
        return True
    provided_user = credentials.username or ""
    provided_pass = credentials.password or ""
    if not (secrets.compare_digest(provided_user, _expected_user) and secrets.compare_digest(provided_pass, _expected_pass)):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized",
            headers={"WWW-Authenticate": "Basic"},
        )
    return True


scheduler = BackgroundScheduler(daemon=True)


def heartbeat_job():
    logger.info("heartbeat: app=%s version=%s port=%s", APP_NAME, APP_VERSION, APP_PORT)


@app.on_event("startup")
def on_startup():
    try:
        scheduler.add_job(heartbeat_job, "interval", minutes=1, id="heartbeat", replace_existing=True)
        scheduler.start()
        logger.info("Scheduler started")
    except Exception as e:
        logger.exception("Failed to start scheduler: %s", e)


@app.get("/healthz")
def healthz():
    return {"status": "ok", "time": datetime.utcnow().isoformat() + "Z"}


@app.get("/")
def index(_: bool = Depends(require_auth)):
    html = f"""
    <html>
        <head><title>{APP_NAME}</title></head>
        <body>
            <h1>{APP_NAME} (scaffold)</h1>
            <p>Version: {APP_VERSION}</p>
            <p>Listening on port: {APP_PORT}</p>
            <p>Config dir: {CONFIG_DIR}</p>
            <p>Log dir: {LOG_DIR}</p>
            <p>This is a scaffold container intended to host a hardlink-based sync tool.</p>
        </body>
    </html>
    """
    return HTMLResponse(content=html, status_code=200)


@app.get("/api/status")
def status_api(_: bool = Depends(require_auth)):
    return JSONResponse(
        {
            "name": APP_NAME,
            "version": APP_VERSION,
            "port": APP_PORT,
            "config_dir": CONFIG_DIR,
            "log_dir": LOG_DIR,
            "scheduler_running": scheduler.running,
        }
    )
