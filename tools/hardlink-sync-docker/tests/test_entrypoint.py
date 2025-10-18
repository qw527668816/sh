import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def test_entrypoint_launches_and_logs_port(tmp_path):
    env = os.environ.copy()
    env["CONFIG_DIR"] = str(tmp_path / "cfg")
    env["LOG_DIR"] = str(tmp_path / "logs")
    # Use a fixed port to avoid collisions
    env["PORT"] = "8199"

    entrypoint = str(Path(__file__).resolve().parents[1] / "entrypoint.sh")
    proc = subprocess.Popen(["/bin/bash", entrypoint], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, text=True)

    found = False
    start = time.time()
    try:
        while time.time() - start < 10:
            line = proc.stdout.readline()
            if not line:
                time.sleep(0.1)
                continue
            if "Selected port:" in line:
                found = True
                break
        assert found, "did not see selected port log"
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
