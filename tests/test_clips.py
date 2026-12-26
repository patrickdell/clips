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
    md = next((owner.main.DATA / "collection").rglob("*-*.md")).read_text("utf-8")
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
    assert len(list((owner.main.DATA / "collection").rglob("*-*.md"))) == 4


def test_flood_is_limited(owner):
    codes = [owner.post("/api/clips", data={"note": "x"}).status_code for _ in range(61)]
    assert codes[-1] == 429 and codes[:60] == [201] * 60


def test_backup(owner):
    owner.post("/api/clips", data={"note": "keep"})
    for _ in range(2):
        assert owner.post("/admin/backup", headers=owner.admin).status_code == 200
    from app.store import Store
    s = Store(owner.main.DATA / "backup" / "clips.db")
    assert len(s.find()) == 1
    s.close()


def add(owner, **data):
    return owner.post("/api/clips", data=data).json()["id"]


def test_hide_and_bring_back(owner):
    a, b = add(owner, note="one"), add(owner, note="two")
    assert owner.patch(f"/api/clips/{a}", json={"hidden": True}).status_code == 200
    r = owner.get("/api/clips").json()
    assert [c["id"] for c in r["clips"]] == [b] and r["hidden"] == 1 and r["topics"] == [{"topic": "Unsorted", "n": 1}]
    assert [c["id"] for c in owner.get("/api/clips?hidden=true").json()["clips"]] == [a]
    assert owner.get("/api/clips?q=one").json()["clips"] == []
    assert owner.get("/api/groups?by=topic").json()["groups"][0]["n"] == 1
    owner.patch(f"/api/clips/{a}", json={"hidden": False})
    assert len(owner.get("/api/clips").json()["clips"]) == 2


def test_topic_by_hand_survives_the_sorter(owner):
    a = add(owner, note="x")
    assert owner.patch(f"/api/clips/{a}", json={"topic": "Games"}).status_code == 200
    owner.main.store.sorted(a, {"topic": "AI", "title": "T", "summary": "S", "tags": []})
    c = owner.get(f"/api/clips/{a}").json()
    assert (c["topic"], c["ai_title"]) == ("Games", "T")
    assert "- Topic: Games" in next((owner.main.DATA / "collection").rglob("*-*.md")).read_text("utf-8")
    for bad in ({"topic": "Hacked"}, {"topic": 5}, {"hidden": "yes"}, []):
        assert owner.patch(f"/api/clips/{a}", json=bad).status_code == 400
    assert owner.patch("/api/clips/0123456789abcdef", json={"hidden": True}).status_code == 404


def test_sites(owner):
    for u in ("https://www.reddit.com/r/ClaudeAI/comments/1/x/", "https://old.reddit.com/r/ClaudeAI/", "https://www.example.com/r/ClaudeAI/", "https://evilreddit.com/r/x/"):
        add(owner, url=u)
    add(owner, note="no link")
    g = {x["name"]: x["n"] for x in owner.get("/api/groups?by=site").json()["groups"]}
    assert g == {"r/ClaudeAI": 2, "example.com": 1, "evilreddit.com": 1, "No link": 1}
    assert len(owner.get("/api/clips", params={"site": "r/ClaudeAI"}).json()["clips"]) == 2
    assert len(owner.get("/api/clips", params={"site": "No link"}).json()["clips"]) == 1


@pytest.mark.parametrize("focus,size", [("0.25,0.5,0.5,0.25", (150, 50)), ("0.9,0,0.5,1", (30, 200)), ("nan,0,1,1", None), ("0,0,inf,1", None),
                                        ("-1,0,1,1", None), ("a", None), ("0,0,1", None), ("0,0,0,0", None)])
def test_cover(owner, focus, size):
    i = owner.post("/api/clips", data={"focus": focus}, files={"image": ("s.png", png())}).json()["id"]
    c = owner.get("/api/clips").json()["clips"][0]
    assert c["cover"] == f"/images/{i}{'-cover' if size else ''}.jpg"
    if size:
        assert Image.open(io.BytesIO(owner.get(c["cover"]).content)).size == size
    owner.delete(f"/api/clips/{i}")
    assert not list((owner.main.DATA / "images").iterdir())


def test_older_database_is_upgraded(tmp_path):
    import sqlite3
    from app import store as st
    db = sqlite3.connect(tmp_path / "old.db"); db.executescript(st.SCHEMA)
    db.execute("INSERT INTO clips(id,created,topic,status) VALUES('a','2026-12-26T00:00:00.000+00:00','','new')"); db.commit(); db.close()
    for _ in range(2):
        s = st.Store(tmp_path / "old.db")
        assert s.find()[0]["hidden"] == 0
        s.close()


def test_why_line_is_removed_from_an_older_database(tmp_path):
    import sqlite3
    import app.store as st
    db = sqlite3.connect(tmp_path / "old.db"); db.executescript(st.SCHEMA)
    db.execute("ALTER TABLE clips ADD COLUMN why TEXT NOT NULL DEFAULT ''")
    db.execute("INSERT INTO clips(id,created,title,summary,topic,why,status) VALUES('a','2026-01-01','T','S','AI','guess','sorted')"); db.commit(); db.close()
    for _ in range(2):      # and opening it again is harmless
        s = st.Store(tmp_path / "old.db")
        c = s.get("a")
        assert "why" not in c and (c["title"], c["summary"], c["topic"], c["status"]) == ("T", "S", "AI", "sorted")
        assert s.find(q="guess") == []
        s.close()
