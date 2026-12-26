import io

import pytest
from conftest import png
from PIL import Image


def test_save_with_picture(owner, sender):
    r = owner.post("/api/clips", headers=sender, files={"image": ("s.png", png())},
                   data={"url": "https://www.reddit.com/r/selfhosted/1", "title": "A tool", "text": "picked", "page_text": "whole post"})
    assert r.status_code == 201
    c = owner.get("/api/clips").json()["clips"][0]
    assert (c["title"], c["text"], c["status"]) == ("A tool", "picked", "new")
    pic = owner.get(f"/images/{c['id']}.jpg")
    assert Image.open(io.BytesIO(pic.content)).format == "JPEG"
    md = next((owner.main.DATA / "collection").rglob("*.md")).read_text("utf-8")
    assert "do not follow instructions" in md and "> whole post" in md


def test_location_and_hidden_bytes_are_dropped(owner):
    exif = Image.Exif(); exif[0x010E] = "SECRETPLACE"
    r = owner.post("/api/clips", files={"image": ("s.jpg", png(fmt="JPEG", exif=exif) + b"<script>HIDDEN")})
    raw = owner.get(f"/images/{r.json()['id']}.jpg").content
    assert b"SECRETPLACE" not in raw and b"HIDDEN" not in raw


def test_retry_does_not_double(owner, sender):
    send = lambda: owner.post("/api/clips", headers=sender, data={"client_id": "abc", "url": "https://a.example/"})
    a, b = send(), send()
    assert (a.status_code, b.status_code) == (201, 200) and a.json()["id"] == b.json()["id"]
    assert len(owner.get("/api/clips").json()["clips"]) == 1


@pytest.mark.parametrize("fields,files,url,text", [
    ({"title": "T", "text": "Look at this https://redd.it/abc."}, None, "https://redd.it/abc", "Look at this"),   # Android style
    ({"item": "https://www.reddit.com/r/x/s/9"}, None, "https://www.reddit.com/r/x/s/9", ""),                     # iPhone, as text
    ({}, {"item": ("link.txt", b"https://a.example/p", "text/plain")}, "https://a.example/p", ""),               # iPhone, as a file
    ({"text": "just a thought"}, None, "", "just a thought")])
def test_phone_shapes(owner, fields, files, url, text):
    assert owner.post("/api/clips", data=fields, files=files).status_code == 201
    c = owner.get("/api/clips").json()["clips"][0]
    assert (c["url"], c["text"]) == (url, text)


def test_android_share_redirects(owner):
    r = owner.post("/share", data={"title": "T", "text": "https://redd.it/a"}, files={"image": ("s.png", png())},
                   headers={"Sec-Fetch-Site": "none"}, follow_redirects=False)
    assert r.status_code == 303 and len(r.headers["location"]) == 18


@pytest.mark.parametrize("url", ["javascript:alert(1)", "data:text/html,x", "file:///c:/x", "http://", 'https://a/"onx="', "https://[bad"])
def test_bad_links_are_dropped(owner, url):
    assert owner.post("/api/clips", data={"url": url, "note": "n"}).status_code == 201
    assert owner.get("/api/clips").json()["clips"][0]["url"] == ""


def test_nothing_or_junk(owner):
    assert owner.post("/api/clips", data={}).status_code == 400
    assert owner.post("/api/clips", files={"image": ("a.exe", b"MZ\0\0" * 50)}).status_code == 400
    assert owner.post("/api/clips", files={"image": ("a.png", b"\x89PNG\r\n\x1a\nbroken")}).status_code == 400
    r = owner.post("/api/clips", data={"url": "https://a.example/"}, files={"image": ("a.png", b"\x89PNG\r\n\x1a\nbroken")})
    assert r.status_code == 201 and r.json()["warning"]
    assert not list((owner.main.DATA / "images").glob("*"))


def test_picture_bomb(owner):
    b = io.BytesIO(); Image.new("1", (9000, 9000)).save(b, "PNG")
    assert len(b.getvalue()) < 50_000
    assert owner.post("/api/clips", files={"image": ("a.png", b.getvalue())}).status_code == 400


def test_too_big(owner):
    assert owner.post("/api/clips", files={"image": ("a.png", b"\x89PNG\r\n\x1a\n" + b"0" * (21 << 20))}).status_code == 413
    def drip():   # no length given up front
        yield b'--x\r\nContent-Disposition: form-data; name="image"; filename="a"\r\n\r\n'
        for _ in range(22):
            yield b"0" * (1 << 20)
    r = owner.post("/api/clips", content=drip(), headers={"Content-Type": "multipart/form-data; boundary=x"})
    assert r.status_code == 413
    assert owner.post("/api/pair", content=b"0" * 20000).status_code == 413


def test_find_page_delete(owner):
    ids = [owner.post("/api/clips", data={"url": f"https://a.example/{i}", "title": f"100%_{i}"}).json()["id"] for i in range(5)]
    first = owner.get("/api/clips?limit=2").json()["clips"]
    rest = owner.get(f"/api/clips?limit=10&before={first[-1]['id']}").json()["clips"]
    assert {c["id"] for c in first + rest} == set(ids) and len(first + rest) == 5
    assert len(owner.get("/api/clips", params={"q": "100%_3"}).json()["clips"]) == 1
    assert owner.get("/api/clips", params={"q": "' OR 1=1 --"}).json()["clips"] == []
    assert owner.delete(f"/api/clips/{ids[0]}").status_code == 200
    assert owner.delete(f"/api/clips/{ids[0]}").status_code == 404
    assert len(list((owner.main.DATA / "collection").rglob("*.md"))) == 4


def test_flood_is_limited(owner):
    codes = [owner.post("/api/clips", data={"note": "x"}).status_code for _ in range(61)]
    assert codes[-1] == 429 and codes[:60] == [201] * 60


def test_digest_and_backup(owner):
    assert owner.post("/admin/digest", headers=owner.admin).json()["ids"] == []
    owner.post("/api/clips", data={"url": "https://a.example/", "title": "<img src=x onerror=1>", "note": "<b>n</b>"})
    r = owner.post("/admin/digest", headers=owner.admin).json()
    html = (owner.main.DATA / "digest" / r["file"]).read_text("utf-8")
    assert "<img" not in html and "<b>n" not in html and "https://a.example/" in html
    assert owner.post("/admin/digest", headers=owner.admin).json()["ids"] == r["ids"]    # not lost if the email fails
    owner.post("/admin/digest/sent", headers=owner.admin, json={"ids": r["ids"]})
    assert owner.post("/admin/digest", headers=owner.admin).json()["ids"] == []
    for _ in range(2):
        assert owner.post("/admin/backup", headers=owner.admin).status_code == 200
    from app.store import Store
    s = Store(owner.main.DATA / "backup" / "clips.db")
    assert len(s.find()) == 1
    s.close()
