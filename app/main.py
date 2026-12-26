"""Clips: a private inbox for things worth keeping from the web."""
import io
import logging
import os
import re
import secrets
import zipfile
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from .guard import COOKIE, Guard, Throttle, TooBig
from .images import NotAnImage, looks_like_image, save_jpeg
from .output import Collection, digest_html, safe_url
from .sorter import Sorter
from .store import CODE_MINUTES, Store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
logging.getLogger("httpx2").setLevel(logging.WARNING)
log = logging.getLogger("clips")

DATA = Path(os.environ.get("CLIPS_DATA", "/data"))
PUBLIC_URL = os.environ.get("CLIPS_PUBLIC_URL", "http://localhost:8087").rstrip("/")
STATIC = Path(__file__).parent / "static"
EXTENSION = Path(__file__).parent.parent / "extension"
INTERESTS = Path(__file__).parent.parent / "interests.md"
ADMIN_FILE = Path(os.environ.get("CLIPS_ADMIN_FILE", "/tmp/clips-admin"))
ADMIN_TOKEN = secrets.token_urlsafe(32)
CLIP_ID = re.compile(r"[0-9a-f]{16}")

store: Store
sorter: Sorter
collection: Collection
pair_misses = Throttle(20, 600)


@asynccontextmanager
async def lifespan(_):
    global store, sorter, collection
    for d in ("images", "collection", "digest", "backup"):
        (DATA / d).mkdir(parents=True, exist_ok=True)
    store = Store(DATA / "clips.db")
    collection = Collection(DATA / "collection")
    sorter = Sorter(store, DATA / "images", INTERESTS, lambda i: collection.write(store.get(i)))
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
            except NotAnImage as e:
                trouble = str(e)
        if not (clip["url"] or clip["text"] or clip["image"] or clip["note"]):
            raise ValueError(trouble or "There was nothing in that clip.")
        clip["trouble"] = trouble
    if not store.add(clip):
        if clip["image"]:
            (DATA / "images" / clip["image"]).unlink(missing_ok=True)
        return store.by_client_id(client_id), False
    try:
        collection.write(store.get(clip["id"]))
    except OSError:
        log.exception("could not write the Markdown copy")   # the clip itself is safe in the database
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
def list_clips(topic: str = "", q: str = "", before: str = "", limit: int = 40):
    found = store.find(topic[:40], q.strip()[:100], before[:16], max(1, min(limit, 100)))
    for c in found:
        for private in ("client_id", "device_id", "next_try", "digested", "attempts"):
            c.pop(private)
        c["page_text"] = c["page_text"][:1500]
    return {"clips": found, "topics": store.topics(), "problem": sorter.problem}


@app.delete("/api/clips/{clip_id}")
def delete_clip(clip_id: str):
    clip = store.get(clip_id) if CLIP_ID.fullmatch(clip_id) else None
    if not clip:
        return fail(404, "No such clip.")
    store.delete(clip_id)
    collection.remove(clip)
    if clip["image"]:
        (DATA / "images" / clip["image"]).unlink(missing_ok=True)
    return {"ok": True}


@app.get("/images/{clip_id}.jpg")
def image(clip_id: str):
    path = DATA / "images" / f"{clip_id}.jpg"
    if not CLIP_ID.fullmatch(clip_id) or not path.exists():
        return fail(404, "No such picture.")
    return FileResponse(path, media_type="image/jpeg", headers={"cache-control": "private, max-age=86400"})


# --- commands run on the server (app/admin.py) -----------------------------------------
@app.post("/admin/code")
def admin_code():
    return {"code": store.new_code("full"), "minutes": CODE_MINUTES}


@app.post("/admin/digest")
def admin_digest():
    clips = store.undigested()
    if not clips:
        return {"ids": [], "file": ""}
    name = f"digest-{datetime.now():%Y-%m-%d}.html"
    (DATA / "digest" / name).write_text(digest_html(clips, PUBLIC_URL, sorter.problem), "utf-8")
    return {"ids": [c["id"] for c in clips], "file": name}


@app.post("/admin/digest/sent")
async def admin_digest_sent(request: Request):
    ids = [i for i in (await request.json())["ids"] if CLIP_ID.fullmatch(str(i))]
    store.mark_digested(ids)
    return {"ok": True}


@app.post("/admin/backup")
def admin_backup():
    store.backup(DATA / "backup" / "clips.db")
    return {"ok": True}


@app.post("/admin/status")
def admin_status():
    return {"clips": {t["topic"]: t["n"] for t in store.topics()}, "devices": len(store.devices()), "problem": sorter.problem}
