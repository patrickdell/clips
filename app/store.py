"""SQLite storage. One process, one connection, one lock. No WAL: the file sits on a Windows bind mount."""
import hashlib
import json
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from .output import site

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices(
  id TEXT PRIMARY KEY, name TEXT NOT NULL, scope TEXT NOT NULL CHECK(scope IN ('full','add')),
  key_hash TEXT NOT NULL UNIQUE, created TEXT NOT NULL, last_used TEXT, revoked TEXT);
CREATE TABLE IF NOT EXISTS codes(
  code_hash TEXT PRIMARY KEY, scope TEXT NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS clips(
  id TEXT PRIMARY KEY, client_id TEXT UNIQUE, created TEXT NOT NULL, device_id TEXT,
  url TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '', text TEXT NOT NULL DEFAULT '',
  page_text TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', image TEXT,
  status TEXT NOT NULL DEFAULT 'new' CHECK(status IN ('new','sorted','failed')),
  topic TEXT NOT NULL DEFAULT '', ai_title TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '',
  tags TEXT NOT NULL DEFAULT '[]',
  attempts INTEGER NOT NULL DEFAULT 0, next_try REAL NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '',
  digested TEXT);  -- digested: no longer used
CREATE INDEX IF NOT EXISTS clips_created ON clips(created);
"""

CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_MINUTES = 10
NO_SITE = "No link"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def digest(secret: str) -> str:
    # Keys are 256 random bits, so a plain hash is enough; codes live ten minutes and guesses are throttled.
    return hashlib.sha256(secret.encode()).hexdigest()


class Store:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=DELETE")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript(SCHEMA)
        columns = [r["name"] for r in self._run("PRAGMA table_info(clips)")]
        if "hidden" not in columns:   # added after the first release
            self._db.execute("ALTER TABLE clips ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0")
        if "why" in columns:   # Claude's guess at why a clip mattered: unreliable, removed
            self._db.execute("ALTER TABLE clips DROP COLUMN why")
        self._db.create_function("SITE", 1, site, deterministic=True)

    def _run(self, sql, args=()):
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def _change(self, sql, args=()) -> int:
        with self._lock:
            return self._db.execute(sql, args).rowcount

    def ping(self):
        self._run("SELECT 1 FROM clips LIMIT 1")

    def close(self):
        with self._lock:
            self._db.close()

    # --- devices and pairing -------------------------------------------------
    def new_code(self, scope: str) -> str:
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
        self._change("DELETE FROM codes WHERE expires < ?", (time.time(),))
        self._change("INSERT INTO codes VALUES(?,?,?)", (digest(code), scope, time.time() + CODE_MINUTES * 60))
        return code

    def redeem(self, code: str, name: str, scope: str):
        """Swap a one-time code for a device key. Returns the key, or None if the code does not allow it."""
        with self._lock:
            row = self._run("SELECT scope FROM codes WHERE code_hash=? AND expires>=?", (digest(code), time.time()))
            if not row or (scope == "full" and row[0]["scope"] != "full"):
                return None
            if self._change("DELETE FROM codes WHERE code_hash=?", (digest(code),)) != 1:
                return None
            key = secrets.token_urlsafe(32)
            self._change("INSERT INTO devices(id,name,scope,key_hash,created) VALUES(?,?,?,?,?)",
                         (secrets.token_hex(6), name[:60] or "Unnamed", scope, digest(key), now()))
            return key

    def device(self, key: str):
        rows = self._run("SELECT id,name,scope,last_used FROM devices WHERE key_hash=? AND revoked IS NULL", (digest(key),))
        if not rows:
            return None
        d = dict(rows[0])
        stamp = now()
        if (d["last_used"] or "")[:15] != stamp[:15]:   # at most one write per ten minutes
            self._change("UPDATE devices SET last_used=? WHERE id=?", (stamp, d["id"]))
        return d

    def devices(self):
        return [dict(r) for r in self._run(
            "SELECT id,name,scope,created,last_used FROM devices WHERE revoked IS NULL ORDER BY created")]

    def revoke(self, device_id: str) -> bool:
        return self._change("UPDATE devices SET revoked=? WHERE id=? AND revoked IS NULL", (now(), device_id)) == 1

    # --- clips -----------------------------------------------------------------
    @staticmethod
    def _clip(row):
        c = dict(row)
        c["tags"] = json.loads(c["tags"])
        return c

    def by_client_id(self, client_id: str):
        rows = self._run("SELECT * FROM clips WHERE client_id=?", (client_id,))
        return self._clip(rows[0]) if rows else None

    def add(self, clip: dict) -> bool:
        """False when this client_id is already stored (a retry of something that did arrive)."""
        cols = ("id", "client_id", "device_id", "url", "title", "text", "page_text", "note", "image")
        return self._change(
            f"INSERT INTO clips({','.join(cols)},created) VALUES({','.join('?' * len(cols))},?) "
            "ON CONFLICT(client_id) DO NOTHING", [clip.get(c) for c in cols] + [now()]) == 1

    def get(self, clip_id: str):
        rows = self._run("SELECT * FROM clips WHERE id=?", (clip_id,))
        return self._clip(rows[0]) if rows else None

    def find(self, topic="", q="", before="", limit=50, site="", hidden=False):
        where, args = ["hidden=?"], [int(hidden)]
        if topic == "Unsorted":
            where.append("topic=''")
        elif topic:
            where.append("topic=?")
            args.append(topic)
        if site:
            where.append("SITE(url)=?")
            args.append("" if site == NO_SITE else site)
        if q:
            like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            fields = ("title", "ai_title", "summary", "text", "note", "url", "tags", "page_text")
            where.append("(" + " OR ".join(f"{f} LIKE ? ESCAPE '\\'" for f in fields) + ")")
            args += [like] * len(fields)
        if before:
            where.append("(created, id) < (SELECT created, id FROM clips WHERE id=?)")
            args.append(before)
        return [self._clip(r) for r in self._run(
            f"SELECT * FROM clips WHERE {' AND '.join(where)} ORDER BY created DESC, id DESC LIMIT ?", args + [limit])]

    def topics(self):
        return [dict(r) for r in self._run(
            "SELECT CASE WHEN topic='' THEN 'Unsorted' ELSE topic END AS topic, COUNT(*) AS n "
            "FROM clips WHERE hidden=0 GROUP BY 1 ORDER BY n DESC")]

    def groups(self, by: str):
        """Topics or sites, most clips first, each with its newest clip that has a picture."""
        out = {}
        for r in self._run("SELECT id, image, topic, SITE(url) AS site FROM clips WHERE hidden=0 ORDER BY created DESC, id DESC"):
            name = r[by] or ("Unsorted" if by == "topic" else NO_SITE)
            g = out.setdefault(name, {"name": name, "n": 0, "clip": ""})
            g["n"] += 1
            if r["image"] and not g["clip"]:
                g["clip"] = r["id"]
        return sorted(out.values(), key=lambda g: -g["n"])

    def set_topic(self, clip_id: str, topic: str):
        self._change("UPDATE clips SET topic=? WHERE id=?", (topic, clip_id))

    def set_hidden(self, clip_id: str, hidden: bool):
        self._change("UPDATE clips SET hidden=? WHERE id=?", (int(hidden), clip_id))

    def hidden_count(self) -> int:
        return self._run("SELECT COUNT(*) AS n FROM clips WHERE hidden=1")[0]["n"]

    def delete(self, clip_id: str) -> bool:
        return self._change("DELETE FROM clips WHERE id=?", (clip_id,)) == 1

    # --- sorting ---------------------------------------------------------------
    def next_unsorted(self):
        rows = self._run("SELECT * FROM clips WHERE status='new' AND next_try<=? ORDER BY created LIMIT 1", (time.time(),))
        return self._clip(rows[0]) if rows else None

    def sorted(self, clip_id: str, r: dict):
        self._change("UPDATE clips SET status='sorted',topic=CASE WHEN topic='' THEN ? ELSE topic END,ai_title=?,summary=?,tags=?,error='' WHERE id=?",
                     (r["topic"], r["title"], r["summary"], json.dumps(r["tags"]), clip_id))

    def sort_failed(self, clip_id: str, error: str, final: bool, wait: float):
        self._change("UPDATE clips SET attempts=attempts+1,error=?,next_try=?,status=? WHERE id=?",
                     (error[:300], time.time() + wait, "failed" if final else "new", clip_id))

    # --- backup -------------------------------------------------------
    def backup(self, target: Path):
        part = target.with_suffix(".part")
        part.unlink(missing_ok=True)
        with self._lock:
            self._db.execute("VACUUM INTO ?", (str(part),))
        check = sqlite3.connect(part)
        try:
            ok = check.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            check.close()
        if ok != "ok":
            raise RuntimeError(f"backup failed its integrity check: {ok}")
        part.replace(target)
