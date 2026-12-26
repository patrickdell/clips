"""Clips: a private inbox for things worth keeping from the web."""
import io
import logging
import os
import re
import secrets
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from .guard import COOKIE, Guard, Throttle, TooBig
from .images import NotAnImage, looks_like_image, save_cover, save_jpeg
from .output import Collection, safe_url, site
from .sorter import Kind, Sorter, Topic
from .store import CODE_MINUTES, Store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
logging.getLogger("httpx2").setLevel(logging.WARNING)
log = logging.getLogger("clips")

DATA = Path(os.environ.get("CLIPS_DATA", "/data"))
STATIC = Path(__file__).parent / "static"
EXTENSION = Path(__file__).parent.parent / "extension"
ADMIN_FILE = Path(os.environ.get("CLIPS_ADMIN_FILE", "/tmp/clips-admin"))
ADMIN_TOKEN = secrets.token_urlsafe(32)
CLIP_ID = re.compile(r"[0-9a-f]{16}")

store: Store
sorter: Sorter
collection: Collection
pair_misses = Throttle(20, 600)


def publish(clip_id: str):
    """Refresh the Markdown copies. The clip itself is already safe in the database."""
    try:
        if clip := store.get(clip_id):
            collection.write({**clip, "items": store.items(clip_id=clip_id)})
        collection.index(store.index(), store.items())
    except OSError:
        log.exception("could not write the Markdown copy")


@asynccontextmanager
async def lifespan(_):
    global store, sorter, collection
    for d in ("images", "collection", "backup"):
        (DATA / d).mkdir(parents=True, exist_ok=True)
    store = Store(DATA / "clips.db")
    collection = Collection(DATA / "collection")
    sorter = Sorter(store, DATA / "images", publish)
    collection.index(store.index(), store.items())
    ADMIN_FILE.unlink(missing_ok=True)
    fd = os.open(ADMIN_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.write(fd, ADMIN_TOKEN.encode())
    os.close(fd)
    sorter.start()
    log.info("ready, sorting %s", "on" if sorter.client else "off (no key)")
    yield
    sorter.stop()
    await run_in_threadpool(sorter.join, 5)
    store.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(Guard, get_store=lambda: store, admin_token=ADMIN_TOKEN)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def fail(status: int, text: str):
    return JSONResponse({"error": text}, status)


@app.exception_handler(TooBig)
async def too_big(_, __):
    return fail(413, "That is too big (limit 20 MB).")


# --- pages ---------------------------------------------------------------------
@app.get("/")
def home():
    return FileResponse(STATIC / "index.html")


@app.get("/add")
def add_page():
    return FileResponse(STATIC / "add.html")


@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/favicon.ico")
def favicon():
    return FileResponse(STATIC / "icon-192.png")


@app.get("/health")
def health():
    store.ping()
    return Response("ok", media_type="text/plain")


# --- connecting devices ------------------------------------------------------------
@app.post("/api/pair")
async def pair(request: Request):
    try:
        body = await request.json()
        code = re.sub(r"[^A-Z0-9]", "", str(body.get("code", "")).upper())
        name, kind = str(body.get("name", "")).strip(), body.get("kind")
    except (ValueError, AttributeError):
        return fail(400, "Bad request.")
    if pair_misses.full("all"):
        return fail(429, "Too many wrong codes. Wait ten minutes.")
    key = store.redeem(code, name, "full" if kind == "browser" else "add")
    if not key:
        pair_misses.hit("all")
        return fail(403, "That code is wrong, used or expired.")
    log.info("device connected (%s)", "browser" if kind == "browser" else "sender")
    if kind != "browser":
        return {"key": key}
    r = JSONResponse({"ok": True})
    r.set_cookie(COOKIE, key, max_age=400 * 86400, httponly=True, secure=True, samesite="lax", path="/")
    return r


@app.get("/api/me")
def me(request: Request):
    d = request.state.device
    return {"name": d["name"], "scope": d["scope"]}


@app.get("/api/devices")
def devices(request: Request):
    return {"devices": store.devices(), "this": request.state.device["id"]}


@app.post("/api/devices/code")
async def device_code(request: Request):
    body = await request.json()
    scope = "full" if body.get("kind") == "browser" else "add"
    return {"code": store.new_code(scope), "minutes": CODE_MINUTES}


@app.delete("/api/devices/{device_id}")
def revoke(device_id: str):
    return {"ok": True} if store.revoke(device_id) else fail(404, "No such device.")


@app.get("/api/extension.zip")
def extension_zip():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(EXTENSION.iterdir()):
            z.write(f, f"clips-button/{f.name}")
    return Response(out.getvalue(), media_type="application/zip",
                    headers={"content-disposition": 'attachment; filename="clips-button.zip"'})


def drop_pictures(clip: dict):
    for name in (f"{clip['id']}.jpg", f"{clip['id']}-cover.jpg"):
        (DATA / "images" / name).unlink(missing_ok=True)


# --- clips ---------------------------------------------------------------------------
def from_text(clip: dict, text: str):
    """Phones often put the link inside the text. Pull it out if there is no link yet."""
    text = text.strip()
    if not text:
        return
    if not clip["url"]:
        m = re.search(r"https?://\S+", text)
        if m and safe_url(m.group().rstrip(".,)]")):
            clip["url"] = safe_url(m.group().rstrip(".,)]"))
            text = (text[:m.start()] + text[m.end():]).strip()
    clip["text"] = (clip["text"] + "\n" + text).strip()[:20000]


async def read_clip(request: Request, device: dict):
    """Returns (clip, was_new) or raises ValueError with a message for the person."""
    async with request.form(max_files=4, max_fields=20, max_part_size=2 * 1024 * 1024) as form:
        client_id = str(form.get("client_id") or "")[:64] or None
        if client_id:
            client_id = f"{device['id']}:{client_id}"
            old = store.by_client_id(client_id)
            if old:
                return old, False
        clip = {"id": secrets.token_hex(8), "client_id": client_id, "device_id": device["id"], "text": "", "image": None,
                "url": safe_url(str(form.get("url") or "")), "title": " ".join(str(form.get("title") or "").split())[:500],
                "note": str(form.get("note") or "").strip()[:5000], "page_text": str(form.get("page_text") or "").strip()[:20000]}
        picture, trouble = None, ""
        for name, value in form.multi_items():
            if isinstance(value, UploadFile):
                data = await value.read()
                if looks_like_image(data):
                    picture = picture or data
                elif data and len(data) < 200_000 and b"\0" not in data:
                    from_text(clip, data.decode("utf-8", "replace"))   # a link or text sent as a file
                elif data:
                    trouble = "That kind of file is not supported."
            elif name in ("text", "item"):
                from_text(clip, str(value))
        if picture:
            try:
                await run_in_threadpool(save_jpeg, picture, DATA / "images" / f"{clip['id']}.jpg")
                clip["image"] = f"{clip['id']}.jpg"
                if form.get("focus"):
                    await run_in_threadpool(save_cover, DATA / "images", clip["id"], str(form["focus"]))
            except NotAnImage as e:
                trouble = str(e)
        if not (clip["url"] or clip["text"] or clip["image"] or clip["note"]):
            raise ValueError(trouble or "There was nothing in that clip.")
        clip["trouble"] = trouble
    if not store.add(clip):
        drop_pictures(clip)
        return store.by_client_id(client_id), False
    publish(clip["id"])
    sorter.wake.set()
    return clip, True


@app.post("/api/clips")
async def add_clip(request: Request):
    try:
        clip, new = await read_clip(request, request.state.device)
    except ValueError as e:
        return fail(400, str(e))
    return JSONResponse({"id": clip["id"], "new": new, "warning": clip.get("trouble", "")}, 201 if new else 200)


@app.post("/share")
async def share(request: Request):
    """Android's share sheet lands here when the Clips page is installed."""
    try:
        clip, _ = await read_clip(request, request.state.device)
    except ValueError:
        return RedirectResponse("/#share-failed", 303)
    return RedirectResponse(f"/#{clip['id']}", 303)


@app.get("/api/clips")
def list_clips(topic: str = "", site: str = "", q: str = "", before: str = "", limit: int = 40, hidden: bool = False):
    found = store.find(topic[:40], q.strip()[:100], before[:16], max(1, min(limit, 100)), site[:260], hidden)
    return {"clips": [public(c) for c in found], "topics": store.topics(), "hidden": store.hidden_count(), "choices": [t.value for t in Topic], "problem": sorter.problem}


def public(c: dict) -> dict:
    for private in ("client_id", "device_id", "next_try", "digested", "attempts"):
        c.pop(private)
    c["page_text"] = c["page_text"][:4000]
    c["site"] = site(c["url"])
    c["cover"] = cover(c["id"]) if c["image"] else ""
    return c


def cover(clip_id: str) -> str:
    name = f"{clip_id}-cover.jpg"
    return "/images/" + (name if (DATA / "images" / name).exists() else f"{clip_id}.jpg")


@app.get("/api/groups")
def groups(by: str = "topic"):
    found = store.groups("site" if by == "site" else "topic")
    return {"groups": [{"name": g["name"], "n": g["n"], "cover": cover(g["clip"]) if g["clip"] else ""} for g in found]}


@app.get("/api/clips/{clip_id}")
def one_clip(clip_id: str):
    clip = store.get(clip_id) if CLIP_ID.fullmatch(clip_id) else None
    return public(clip) if clip else fail(404, "That clip is gone.")


@app.patch("/api/clips/{clip_id}")
async def change_clip(clip_id: str, request: Request):
    """Pick a topic by hand (the sorter keeps it, and still adds a title and summary), or hide and show a clip."""
    try:
        body = await request.json()
        topic, hidden = body.get("topic"), body.get("hidden")
    except (ValueError, AttributeError):
        return fail(400, "Bad request.")
    if topic is not None and topic not in ["", *(t.value for t in Topic)]:
        return fail(400, "No such topic.")
    if hidden is not None and not isinstance(hidden, bool):
        return fail(400, "Bad request.")
    if not CLIP_ID.fullmatch(clip_id) or not store.get(clip_id):
        return fail(404, "That clip is gone.")
    if hidden is not None:
        store.set_hidden(clip_id, hidden)
    if topic is not None:
        store.set_topic(clip_id, topic)
    publish(clip_id)
    return {"ok": True}


@app.delete("/api/clips/{clip_id}")
def delete_clip(clip_id: str):
    clip = store.get(clip_id) if CLIP_ID.fullmatch(clip_id) else None
    if not clip:
        return fail(404, "No such clip.")
    store.delete(clip_id)
    collection.remove(clip)
    publish(clip_id)
    drop_pictures(clip)
    return {"ok": True}


# --- takeaways -------------------------------------------------------------------------
@app.get("/api/items")
def list_items(kind: str = "", state: str = "open"):
    if kind not in ["", *(k.value for k in Kind)] or state not in ("open", "done"):
        return fail(400, "Bad request.")
    found = [{"id": i["id"], "kind": i["kind"], "text": i["text"], "quote": i["quote"], "clip": i["clip_id"],
              "title": i["ai_title"] or i["title"] or "Clip", "site": site(i["url"]), "topic": i["topic"]} for i in store.items(state, kind)]
    return {"items": found, "kinds": [k.value for k in Kind], **store.item_counts()}


@app.patch("/api/items/{item_id}")
async def change_item(item_id: int, request: Request):
    try:
        state = (await request.json()).get("state")
    except (ValueError, AttributeError):
        return fail(400, "Bad request.")
    if state not in ("open", "done", "removed"):
        return fail(400, "Bad request.")
    clip_id = store.set_item(item_id, state)
    if not clip_id:
        return fail(404, "That is gone.")
    publish(clip_id)
    return {"ok": True}


@app.get("/images/{clip_id}.jpg")
def image(clip_id: str):
    path = DATA / "images" / f"{clip_id}.jpg"
    if not CLIP_ID.fullmatch(clip_id.removesuffix("-cover")) or not path.exists():
        return fail(404, "No such picture.")
    return FileResponse(path, media_type="image/jpeg", headers={"cache-control": "private, max-age=86400"})


# --- commands run on the server (app/admin.py) -----------------------------------------
@app.post("/admin/code")
def admin_code():
    return {"code": store.new_code("full"), "minutes": CODE_MINUTES}


@app.post("/admin/backup")
def admin_backup():
    store.backup(DATA / "backup" / "clips.db")
    return {"ok": True}


@app.post("/admin/status")
def admin_status():
    return {"clips": {t["topic"]: t["n"] for t in store.topics()}, "devices": len(store.devices()), "topics": store.corrections(), "problem": sorter.problem}
