"""Durable admitted requests, bounded serial work and revisioned cancellation."""

from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
import uuid

from .contract import Conflict, canonical, now, sha


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS jobs(
                    id TEXT PRIMARY KEY, request_key TEXT UNIQUE NOT NULL,
                    payload TEXT NOT NULL, payload_sha TEXT NOT NULL,
                    request TEXT, state TEXT NOT NULL, revision INTEGER NOT NULL,
                    token TEXT, manifest_sha TEXT, error TEXT,
                    created TEXT NOT NULL, updated TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events(
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL REFERENCES jobs(id),
                    at TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL);
            """)

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.path, timeout=3)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def event(self, db, ident, kind, detail):
        count = db.execute(
            "SELECT count(*) FROM events WHERE job_id=?", (ident,)
        ).fetchone()[0]
        if count >= 80:
            raise Conflict("Job audit budget reached")
        db.execute(
            "INSERT INTO events(job_id,at,kind,detail) VALUES(?,?,?,?)",
            (ident, now(), kind, canonical(detail).decode()),
        )

    @staticmethod
    def parse(row):
        result = dict(row)
        result["payload"] = json.loads(result["payload"])
        result["request"] = json.loads(result["request"]) if result["request"] else None
        return result

    def get(self, ident):
        with self.transaction() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (ident,)).fetchone()
            if row is None:
                raise KeyError("Unknown recovery job")
            result = self.parse(row)
            result["events"] = [
                dict(item, detail=json.loads(item["detail"]))
                for item in db.execute(
                    "SELECT * FROM events WHERE job_id=? ORDER BY sequence", (ident,)
                )
            ]
            return result

    def listing(self):
        with self.transaction() as db:
            return [
                self.parse(row)
                for row in db.execute(
                    "SELECT * FROM jobs ORDER BY created DESC,id DESC LIMIT 40"
                )
            ]

    def submit(self, key, payload):
        encoded = canonical(payload)
        with self.transaction() as db:
            previous = db.execute(
                "SELECT id,payload_sha FROM jobs WHERE request_key=?", (key,)
            ).fetchone()
            if previous:
                if previous["payload_sha"] != sha(encoded):
                    raise Conflict("Request key is bound to different immutable inputs")
                return previous["id"], False
            if db.execute("SELECT count(*) FROM jobs").fetchone()[0] >= 40:
                raise Conflict("This workspace reached 40 jobs; choose a new workspace")
            if (
                db.execute(
                    "SELECT count(*) FROM jobs WHERE state IN ('queued','running','cancelling')"
                ).fetchone()[0]
                >= 3
            ):
                raise Conflict("Three jobs already occupy the bounded queue")
            ident, stamp = uuid.uuid4().hex, now()
            db.execute(
                "INSERT INTO jobs(id,request_key,payload,payload_sha,state,revision,created,updated) VALUES(?,?,?,?,'queued',1,?,?)",
                (ident, key, encoded.decode(), sha(encoded), stamp, stamp),
            )
            self.event(db, ident, "admitted", {"payload_sha256": sha(encoded)})
            return ident, True

    def claim(self):
        with self.transaction() as db:
            row = db.execute(
                "SELECT * FROM jobs WHERE state='queued' ORDER BY created,id LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            token = uuid.uuid4().hex
            request = {**json.loads(row["payload"]), "id": row["id"], "attempt": token}
            db.execute(
                "UPDATE jobs SET state='running',token=?,request=?,revision=revision+1,updated=? WHERE id=?",
                (token, canonical(request).decode(), now(), row["id"]),
            )
            self.event(db, row["id"], "claimed", {"attempt": token})
            return request

    def cancel(self, ident, revision):
        with self.transaction() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (ident,)).fetchone()
            if row is None:
                raise KeyError("Unknown recovery job")
            if row["revision"] != revision or row["state"] not in ("queued", "running"):
                raise Conflict("Job changed or can no longer be cancelled")
            state = "cancelled" if row["state"] == "queued" else "cancelling"
            db.execute(
                "UPDATE jobs SET state=?,revision=revision+1,updated=? WHERE id=?",
                (state, now(), ident),
            )
            self.event(db, ident, "cancel-requested", {})

    def finish(self, ident, token, state, manifest=None, error=None, recovered=False):
        if state not in ("completed", "rejected", "failed", "cancelled", "interrupted"):
            raise ValueError("Invalid terminal state")
        with self.transaction() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (ident,)).fetchone()
            if (
                row is None
                or row["token"] != token
                or row["state"] not in ("running", "cancelling")
            ):
                raise Conflict("Worker no longer owns this job")
            if row["state"] == "cancelling" and manifest is not None and not recovered:
                raise Conflict("Cancellation won before artifact acceptance")
            if (state in ("completed", "rejected")) != (manifest is not None):
                raise Conflict(
                    "Only verified accepted results bind an artifact manifest"
                )
            db.execute(
                "UPDATE jobs SET state=?,manifest_sha=?,error=?,token=NULL,revision=revision+1,updated=? WHERE id=?",
                (state, manifest, str(error)[:500] if error else None, now(), ident),
            )
            self.event(
                db,
                ident,
                "accepted-after-recovery" if recovered else "terminal",
                {
                    "state": state,
                    "manifest_sha256": manifest,
                    "error": str(error)[:500] if error else None,
                },
            )
