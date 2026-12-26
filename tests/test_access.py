import pytest
from conftest import png

PRIVATE = [("GET", "/api/me"), ("GET", "/api/clips"), ("POST", "/api/clips"), ("GET", "/api/devices"), ("GET", "/api/extension.zip"), ("POST", "/api/devices/code"),
           ("DELETE", "/api/devices/abc"), ("DELETE", "/api/clips/0123456789abcdef"), ("PATCH", "/api/clips/0123456789abcdef"), ("GET", "/api/clips/0123456789abcdef"), ("GET", "/api/groups"), ("GET", "/images/0123456789abcdef-cover.jpg"), ("GET", "/images/0123456789abcdef.jpg"),
           ("POST", "/share"), ("GET", "/docs"), ("GET", "/openapi.json"), ("GET", "/anything")]


@pytest.mark.parametrize("method,path", PRIVATE)
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer nope"}, {"Cookie": "clips_key=nope"}, {"Authorization": "Bearer "}])
def test_strangers_get_nothing(server, method, path, headers):
    assert server.request(method, path, headers=headers).status_code == 401


def test_every_route_is_covered(server):
    """A new route must be private unless it is on the short public list."""
    from app.guard import PUBLIC
    for r in server.main.app.routes:
        path = r.path.replace("{clip_id}", "0123456789abcdef").replace("{device_id}", "x")
        if path in PUBLIC or path.startswith("/static"):
            continue
        for m in r.methods - {"HEAD"}:
            assert server.request(m, path).status_code == (404 if path.startswith("/admin/") else 401), path


def test_admin_needs_token_and_never_through_the_tunnel(server):
    assert server.post("/admin/code").status_code == 404
    assert server.post("/admin/code", headers={"X-Admin-Token": "x"}).status_code == 404
    assert server.post("/admin/code", headers={**server.admin, "CF-Ray": "abc"}).status_code == 404
    assert server.post("/admin/code", headers=server.admin).status_code == 200


def test_code_works_once(server):
    code = server.post("/admin/code", headers=server.admin).json()["code"]
    body = {"code": f" {code[:4].lower()} {code[4:]}", "name": "x", "kind": "sender"}
    assert server.post("/api/pair", json=body).status_code == 200
    assert server.post("/api/pair", json=body).status_code == 403


def test_code_expires(server, monkeypatch):
    code = server.post("/admin/code", headers=server.admin).json()["code"]
    import app.store as s
    real = s.time.time
    monkeypatch.setattr(s.time, "time", lambda: real() + 601)
    assert server.post("/api/pair", json={"code": code, "name": "x", "kind": "sender"}).status_code == 403


def test_guessing_is_throttled(server):
    got = [server.post("/api/pair", json={"code": "AAAAAAAA", "name": "x"}).status_code for _ in range(22)]
    assert got == [403] * 20 + [429] * 2


@pytest.mark.parametrize("body", ["[]", "5", "{", "null", '{"code": []}'])
def test_bad_pair_bodies(server, body):
    assert server.post("/api/pair", content=body).status_code in (400, 403)


def test_send_code_cannot_make_a_full_device(owner):
    code = owner.post("/api/devices/code", json={"kind": "sender"}).json()["code"]
    assert owner.post("/api/pair", json={"code": code, "name": "x", "kind": "browser"}).status_code == 403


def test_send_only_device_cannot_read(owner, sender):
    owner.cookies.clear()
    clip = owner.post("/api/clips", headers=sender, data={"url": "https://a.example/"}, files={"image": ("a.png", png())})
    assert clip.status_code == 201
    for method, path in PRIVATE:
        if (method, path) not in (("POST", "/api/clips"), ("GET", "/api/me")):
            assert owner.request(method, path, headers=sender).status_code == 403, path
    assert owner.get(f"/images/{clip.json()['id']}.jpg", headers=sender).status_code == 403


def test_revoked_device_is_out(owner, sender):
    d = next(d for d in owner.get("/api/devices").json()["devices"] if d["name"] == "Button")
    assert owner.delete(f"/api/devices/{d['id']}").status_code == 200
    cookies = dict(owner.cookies)
    owner.cookies.clear()
    assert owner.post("/api/clips", headers=sender, data={"url": "https://a.example/"}).status_code == 401
    assert cookies


@pytest.mark.parametrize("headers", [{"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}, {"Sec-Fetch-Site": "none"},
                                     {"Sec-Fetch-Site": "", "Origin": "https://evil.example"}, {"Sec-Fetch-Site": "", "Origin": "null"}, {"Sec-Fetch-Site": ""}])
def test_other_sites_cannot_use_the_cookie(owner, headers):
    assert owner.post("/api/clips", data={"url": "https://a.example/"}, headers=headers).status_code == 403


def test_cookie_flags(server):
    code = server.post("/admin/code", headers=server.admin).json()["code"]
    c = server.post("/api/pair", json={"code": code, "name": "x", "kind": "browser"}).headers["set-cookie"].lower()
    assert "httponly" in c and "secure" in c and "samesite=lax" in c


def test_keys_are_not_stored(owner, sender):
    raw = (owner.main.DATA / "clips.db").read_bytes()
    assert sender["Authorization"][7:].encode() not in raw


def test_headers_on_every_answer(server):
    for path in ("/", "/api/me", "/static/app.js", "/health"):
        h = server.get(path).headers
        assert "default-src 'none'" in h["content-security-policy"] and h["x-content-type-options"] == "nosniff"
        assert "server" not in h
    assert server.get("/health").text == "ok"
