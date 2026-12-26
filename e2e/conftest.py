"""Browser tests against a throwaway server on localhost. Never touches the live app or real sites."""
import http.server
import json
import os
import pathlib
import shutil
import signal
import subprocess
import threading
import time
import urllib.request

import pytest
from playwright.sync_api import sync_playwright

SITE = "http://localhost:8080"
PAGE = """<!doctype html><title>I built a thing &lt;b&gt;</title><body style="margin:0;background:rgb(200,30,90)">
<nav>MENU JUNK</nav><shreddit-post><div><template shadowrootmode="open"><canvas width=600 height=300 style="background:rgb(20,160,60)"></canvas></template></div><h1 id=h>My NAS tool v2</h1><p>It syncs <b id=pick>forty terabytes</b> nightly.</p></shreddit-post>"""


POST = """<article><shreddit-post permalink="/r/homelab/comments/id{n}/post_{n}/" post-title="Post number {n}" style="display:block;height:{h}px;border:1px solid">
<h2>Post number {n}</h2><p>words of post {n}</p></shreddit-post></article>"""
FEED = '<!doctype html><title>Reddit feed</title><body style="margin:0"><main><h1>r/homelab</h1>%s</main>'


class Server:
    def __init__(self, tmp):
        self.env = {**os.environ, "CLIPS_DATA": str(tmp / "data"), "CLIPS_ADMIN_FILE": "/tmp/clips-admin", "CLIPS_PUBLIC_URL": SITE}
        self.data = tmp / "data"

    def start(self):
        self.p = subprocess.Popen(["python3", "-m", "uvicorn", "app.main:app", "--port", "8080", "--log-level", "warning"], env=self.env)
        for _ in range(100):
            try:
                return urllib.request.urlopen(SITE + "/health", timeout=1).read()
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("server did not start")

    def stop(self):
        self.p.send_signal(signal.SIGTERM); self.p.wait(10)

    def code(self):
        out = subprocess.run(["python3", "-m", "app.admin", "code"], env=self.env, capture_output=True, text=True, check=True).stdout
        return out.split("\n")[1].strip()


@pytest.fixture
def server(tmp_path):
    s = Server(tmp_path); s.start()
    yield s
    s.stop()


@pytest.fixture
def strict_page():
    """A page with the kind of security policy big sites use: no outside connections, frames or scripts."""
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("content-type", "text/html")
            self.send_header("content-security-policy", "default-src 'none'; style-src 'unsafe-inline'")
            self.send_header("cross-origin-opener-policy", "same-origin")
            tall = {"/feed": 700, "/short": 200}.get(self.path)
            body = FEED % "".join(POST.format(n=n, h=tall) for n in range(1, 9)) if tall else PAGE
            self.end_headers(); self.wfile.write(body.encode())
        def log_message(self, *a): pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 9000), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield "http://localhost:9000/r/selfhosted/1"
    s.shutdown()


@pytest.fixture
def pw():
    with sync_playwright() as p:
        yield p


@pytest.fixture
def extension(tmp_path):
    """The shipped extension, changed only to talk to the local server."""
    d = tmp_path / "ext"
    shutil.copytree("/srv/extension", d)
    (d / "config.js").write_text(f"export const SERVER = '{SITE}';")
    m = json.loads((d / "manifest.json").read_text())
    m["host_permissions"] = [SITE + "/*"]
    (d / "manifest.json").write_text(json.dumps(m))
    return d


def connect(page, server, name="Test PC"):
    page.goto(SITE)
    page.fill("#code", server.code().lower())
    page.fill("#device-name", name)
    page.click("#pair button")
    page.wait_for_selector("#list:not([hidden])")
