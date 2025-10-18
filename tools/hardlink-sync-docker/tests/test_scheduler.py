import os
import tempfile
import time
from pathlib import Path

from tools.hardlink_sync_docker.app.scheduler import create_scheduler
from tools.hardlink_sync_docker.app.config import SyncConfig, RuntimeState, get_config_dir, get_log_dir
from tools.hardlink_sync_docker.app.main import run_sync


def test_scheduler_trigger_now(tmp_path):
    os.environ["CONFIG_DIR"] = str(tmp_path / "cfg")
    os.environ["LOG_DIR"] = str(tmp_path / "logs")

    src = tmp_path / "s"; dst = tmp_path / "d"
    src.mkdir(); dst.mkdir()
    cfg = SyncConfig(sources=[str(src)], destination=str(dst), delay_seconds=0)
    cfg.validate(); cfg.save()

    state = RuntimeState()

    ran = {"count": 0}

    def job():
        run_sync(cfg, state)
        ran["count"] += 1

    sch = create_scheduler(5, job)
    sch.start()
    try:
        # trigger immediately
        sch.trigger_now()
        # wait a bit for run to finish
        for _ in range(20):
            if ran["count"] > 0 and not state.running:
                break
            time.sleep(0.2)
        assert ran["count"] > 0
    finally:
        sch.shutdown()
