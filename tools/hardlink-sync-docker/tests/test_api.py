import base64
import json
import os
import socket
import threading
import time
from urllib import request, error


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def http_get(url, auth=None):
    req = request.Request(url)
    if auth:
        req.add_header("Authorization", auth)
    with request.urlopen(req, timeout=5) as resp:
        return resp.getcode(), resp.read().decode("utf-8")


def http_post(url, data=None, auth=None):
    headers = {"Content-Type": "application/json"}
    if auth:
        headers["Authorization"] = auth
    payload = None if data is None else json.dumps(data).encode("utf-8")
    req = request.Request(url, data=payload, headers=headers, method="POST")
    with request.urlopen(req, timeout=10) as resp:
        return resp.getcode(), resp.read().decode("utf-8")


def make_basic_auth(user, pw):
    token = base64.b64encode(f"{user}:{pw}".encode()).decode()
    return f"Basic {token}"


def start_server_with_env(tmpdir, port=None, with_auth=False):
    os.environ["CONFIG_DIR"] = str(tmpdir / "cfg")
    os.environ["LOG_DIR"] = str(tmpdir / "logs")
    if with_auth:
        os.environ["BASIC_AUTH_USER"] = "u"
        os.environ["BASIC_AUTH_PASS"] = "p"
    else:
        os.environ.pop("BASIC_AUTH_USER", None)
        os.environ.pop("BASIC_AUTH_PASS", None)

    from tools.hardlink_sync_docker.app import main as app_main
    from tools.hardlink_sync_docker.app.config import SyncConfig

    # Create sample config with valid paths
    src = tmpdir / "src"
    dst = tmpdir / "dst"
    src.mkdir(parents=True, exist_ok=True)
    dst.mkdir(parents=True, exist_ok=True)
    cfg = SyncConfig(sources=[str(src)], destination=str(dst))
    cfg.validate()
    cfg.save()

    server_port = port or free_port()

    server = app_main.start_http_server(server_port)
    app_main.STATE.port = server.server_port
    app_main.STATE.init_scheduler()

    th = threading.Thread(target=app_main.run_server_forever, args=(server,), daemon=True)
    th.start()
    time.sleep(0.2)
    return app_main, server


def test_healthz_and_port(tmp_path):
    app_main, server = start_server_with_env(tmp_path)
    base = f"http://127.0.0.1:{server.server_port}"

    code, body = http_get(base + "/healthz")
    assert code == 200
    assert body.strip() == "ok"

    code, body = http_get(base + "/api/port")
    assert code == 200
    data = json.loads(body)
    assert data["port"] == server.server_port

    server.shutdown()


def test_api_config_and_run(tmp_path):
    app_main, server = start_server_with_env(tmp_path)
    base = f"http://127.0.0.1:{server.server_port}"

    # fetch config
    code, body = http_get(base + "/api/config")
    assert code == 200
    cfg = json.loads(body)["config"]
    assert cfg["sources"] and cfg["destination"]

    # update config
    cfg["delay_seconds"] = 0
    code, body = http_post(base + "/api/config", cfg)
    assert code == 200
    assert json.loads(body)["ok"] is True

    # run now
    code, body = http_post(base + "/api/run")
    assert code == 200
    out = json.loads(body)
    assert "log_file" in out

    # Wait for completion
    for _ in range(20):
        code, body = http_get(base + "/api/status")
        data = json.loads(body)
        if not data.get("running") and data.get("last_run_end"):
            break
        time.sleep(0.2)
    else:
        assert False, "run did not finish"

    # get logs
    code, body = http_get(base + "/api/logs")
    assert code == 200
    logs = json.loads(body)
    assert isinstance(logs.get("log"), list)

    server.shutdown()


def test_basic_auth(tmp_path):
    app_main, server = start_server_with_env(tmp_path, with_auth=True)
    base = f"http://127.0.0.1:{server.server_port}"

    # healthz open
    code, body = http_get(base + "/healthz")
    assert code == 200

    # protected endpoint without auth
    try:
        http_get(base + "/api/status")
        assert False, "expected unauthorized"
    except error.HTTPError as e:
        assert e.code == 401

    auth = make_basic_auth("u", "p")
    code, body = http_get(base + "/api/status", auth=auth)
    assert code == 200

    server.shutdown()
