import importlib
import io
import os

import pytest
from fastapi.testclient import TestClient
from PIL import Image


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIPS_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("CLIPS_ADMIN_FILE", str(tmp_path / "admin"))
    monkeypatch.setenv("CLIPS_PUBLIC_URL", "https://clips.example")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    import app.main as m
    m = importlib.reload(m)
    with TestClient(m.app, base_url="https://testserver") as c:
        c.main = m
        c.admin = {"X-Admin-Token": open(os.environ["CLIPS_ADMIN_FILE"]).read()}
        yield c


@pytest.fixture
def owner(server):
    """A connected browser (cookie)."""
    code = server.post("/admin/code", headers=server.admin).json()["code"]
    assert server.post("/api/pair", json={"code": code, "name": "PC", "kind": "browser"}).status_code == 200
    server.headers["Sec-Fetch-Site"] = "same-origin"
    return server


@pytest.fixture
def sender(owner):
    """Headers of a send-only device."""
    code = owner.post("/api/devices/code", json={"kind": "sender"}).json()["code"]
    key = owner.post("/api/pair", json={"code": code, "name": "Button", "kind": "sender"}).json()["key"]
    return {"Authorization": "Bearer " + key}


def png(size=(300, 200), fmt="PNG", **kw):
    b = io.BytesIO()
    Image.new("RGB", size, "teal").save(b, fmt, **kw)
    return b.getvalue()
