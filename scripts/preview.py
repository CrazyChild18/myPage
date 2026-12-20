"""Reproducible local preview on macOS/Linux. No docker or system PostgreSQL needed."""

import argparse
import contextlib
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from urllib.parse import quote
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

import pgserver
from dotenv import dotenv_values
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
BIN = Path(pgserver.__file__).resolve().parent / "pginstall/bin"


def secret(path):
    if not path.is_file():
        path.write_text(secrets.token_urlsafe(24))
        path.chmod(0o600)
    return path.read_text().strip()


@contextlib.contextmanager
def postgres(directory):
    data = directory / "postgres"
    if not (data / "PG_VERSION").is_file():
        subprocess.run(
            [
                BIN / "initdb",
                "-U",
                "preview",
                "--locale=C",
                "--encoding=UTF8",
                "-A",
                "trust",
                "-D",
                data,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
    # Short, private Unix socket to keep the demo detached from any deployed server.
    with tempfile.TemporaryDirectory(prefix="voyage-", dir="/tmp") as socket:
        ctl = [BIN / "pg_ctl", "-w", "-D", data]
        subprocess.run(
            [*ctl, "-l", directory / "postgres.log", "-o", f"-k {socket} -h ''", "start"], check=True
        )
        try:
            yield "postgresql://preview@/postgres?host=" + socket
        finally:
            subprocess.run([*ctl, "-m", "fast", "stop"], check=True)


@contextlib.contextmanager
def serve(app, port=0):
    server = make_server("127.0.0.1", port, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def smoke(url, assistant):
    client = build_opener(ProxyHandler({}), HTTPCookieProcessor())

    def call(path, data=None):
        req = Request(
            url + "/api/" + path,
            headers={"Content-Type": "application/json", "X-Voyage-Client": "web"},
            data=json.dumps(data).encode() if data is not None else None,
        )
        with client.open(req, timeout=140) as result:
            return json.load(result)

    call("auth/login", dict(username="voyager", password=os.environ["BOOTSTRAP_PASSWORD"]))
    trips = call("trips")
    assert len(trips) == 6
    assert len(call("trips/" + quote(trips[0]["slug"]) + "/bundle")["itinerary_items"]) > 0
    if assistant:
        assert call("assistant/health") == dict(ready=True, demo=True)
        stream = call("assistant/chat?format=json", dict(message="新建下周末的杭州两日游"))
        tools = {s["data"]["name"] for s in stream if s["event"] == "tool"}
        assert {"get_trip_context", "propose_trip"} <= tools
        proposal = next(s["data"] for s in stream if s["event"] == "proposal")
        target = "assistant/proposals/" + proposal["id"]
        created = call(target + "/apply", dict(confirm=True))
        trip = call("trips/" + quote(created["created_slug"]) + "/bundle")
        assert len(trip["itinerary_items"]) == 2
        call(target + "/undo", dict(expected_revision=trip["revision"], confirm=True))
        assert len(call("trips")) == 6

        path = "trips/" + quote(next(t for t in trips if "大连" in t["title"])["slug"])
        before = call(path + "/bundle")
        stream = call(path + "/assistant/chat?format=json", dict(message="把第一项活动推迟半小时"))
        proposal = next(s["data"] for s in stream if s["event"] == "proposal")
        assert proposal["changes"][0]["op"] == "update"
        target = path + "/assistant/proposals/" + proposal["id"]
        assert call(path + "/bundle")["revision"] == before["revision"]
        changed = call(target + "/apply", dict(expected_revision=before["revision"]))
        shifted = call(path + "/bundle")["itinerary_items"][0]
        assert (shifted["time"], shifted["end_time"]) == ("09:30", "11:00")
        call(target + "/undo", dict(expected_revision=changed["revision"]))
        assert call(path + "/bundle")["itinerary_items"][0]["time"] == "09:00"
    print("Preview smoke passed.", flush=True)


def run(args):
    if os.geteuid() == 0:
        raise SystemExit("Use a regular account for local development.")
    os.umask(0o077)
    os.chdir(ROOT)
    runtime = ROOT / ".runtime"
    runtime.mkdir(exist_ok=True)
    with contextlib.ExitStack() as stack:
        if args.check:
            directory = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=runtime)))
        else:
            directory = runtime / "preview"
            directory.mkdir(exist_ok=True)
        # No production DSN, model API key, credentials or HTTP proxy inherited by default.
        keep = {
            k: v
            for k, v in os.environ.items()
            if k in ("PATH", "HOME", "LANG", "LC_ALL", "SSL_CERT_FILE", "TMPDIR")
        }
        os.environ.clear()
        os.environ.update(keep)
        db = stack.enter_context(postgres(directory))
        os.environ.update(
            DATABASE_URL=db,
            PYTHON_DOTENV_DISABLED="1",
            SESSION_COOKIE_SECURE="0",
            SECRET_KEY=secret(directory / "secret"),
            UPLOAD_DIR=str(directory / "uploads"),
            BOOTSTRAP_USERNAME="voyager",
            BOOTSTRAP_PASSWORD=secret(directory / "password"),
            ASSISTANT_DEMO="1",
            NO_PROXY="localhost,127.0.0.1,restapi.amap.com,apis.map.qq.com",
        )
        if args.maps and not args.check:
            allowed = {
                "TENCENT_MAP_SERVICE_KEY",
                "TENCENT_MAP_SERVICE_SK",
                "TENCENT_MAP_JS_KEY",
                "ENABLE_AMAP",
                "DEFAULT_DOMESTIC_MAP_PROVIDER",
                "AMAP_WEB_SERVICE_KEY",
                "VITE_AMAP_JS_API_KEY",
                "VITE_AMAP_SECURITY_CODE",
                "GOOGLE_MAPS_API_KEY",
                "GOOGLE_MAPS_BROWSER_KEY",
                "VITE_GOOGLE_MAPS_BROWSER_KEY",
                "GOOGLE_MAPS_JS_ENABLED",
                "HTTP_PROXY",
                "HTTPS_PROXY",
                "http_proxy",
                "https_proxy",
            }
            os.environ.update(
                {k: v for k, v in dotenv_values(runtime / "maps.env").items() if k in allowed and v}
            )
        if args.check:
            subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
                check=True,
                env={**os.environ, "VOYAGE_TEST_DATABASE_URL": db},
            )
            subprocess.run(["npm", "--prefix", "frontend", "test"], check=True)
        first = directory / "seeded"
        if not first.exists():
            subprocess.run(
                [sys.executable, "-m", "scripts.seed_preview"],
                env={**os.environ, "SEED_DEMO": "1"},
                check=True,
            )
            first.touch()
        if not args.no_assistant:
            from scripts import preview_model

            model = stack.enter_context(serve(preview_model.app))
            home = directory / "dsh"
            work = directory / "work"
            work.mkdir(exist_ok=True)
            shutil.copytree(
                ROOT / "bridge/profile", home / "profiles/travel-assistant", dirs_exist_ok=True
            )
            os.environ.update(
                DSH_HOME=str(home),
                DSH_WORKDIR=str(work),
                DSH_BIN=str(ROOT / "bridge/node_modules/.bin/dsh"),
                TRAVEL_MODEL_URL=model + "/v1",
                TRAVEL_MODEL="travel-test",
                TRAVEL_MODEL_KEY="local-fixture",
                DSH_BRIDGE_TOKEN=secrets.token_urlsafe(36),
            )
            from bridge import run as bridge

            os.environ["DSH_BRIDGE_URL"] = stack.enter_context(serve(bridge.app))
        from backend.app import app

        url = stack.enter_context(serve(app, 0 if args.check else args.port))
        os.environ["VP_TOOL_ENDPOINT"] = url + "/api/assistant/tool"
        if args.check:
            smoke(url, not args.no_assistant)
            return
        print(
            f"VoyagePlanner  {url}/   用户名 voyager   本地密码文件 {directory / 'password'}", flush=True
        )
        stop = threading.Event()
        for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(signum, lambda *_: stop.set())
        stop.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="run disposable database tests and HTTP smoke"
    )
    parser.add_argument(
        "--maps", action="store_true", help="read map provider settings only from .runtime/maps.env"
    )
    parser.add_argument("--port", type=int, default=18926)
    parser.add_argument("--no-assistant", action="store_true")
    run(parser.parse_args())
