"""One local SQLite database. Images share transactions with their metadata."""
import json
import sqlite3
import shutil
import time
import uuid
from contextlib import contextmanager

from fastapi import HTTPException

from .notification import NotificationImages
from .sessions import Profile, ProfileRequest


class Store:
    def __init__(self, path, days, mb, notification_images=False):
        self.media = NotificationImages(path.parent, notification_images)
        self.path = path
        self.cleanup_failed = False
        self.days = days
        self.limit = mb * 1024**2
        with self.db() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 7:
                raise RuntimeError("Database is newer than this app")
            if version == 0:
                db.executescript("""
                    PRAGMA auto_vacuum=INCREMENTAL;
                    BEGIN;
                    CREATE TABLE refs(id TEXT PRIMARY KEY, name TEXT, image BLOB);
                    CREATE TABLE events(
                        id TEXT PRIMARY KEY, request_id TEXT UNIQUE,
                        created REAL, source TEXT, image BLOB, result TEXT,
                        notify REAL, attempts INTEGER DEFAULT 0);
                    CREATE INDEX by_age ON events(created);
                    PRAGMA user_version=1;
                    COMMIT;
                """)

            if version < 2:
                db.executescript("""
                    BEGIN;
                    CREATE TABLE people(name TEXT PRIMARY KEY, tags TEXT DEFAULT '[]');
                    INSERT INTO people(name) SELECT DISTINCT name FROM refs;
                    CREATE TABLE reviews(event TEXT, face INTEGER, name TEXT,
                        PRIMARY KEY(event,face), FOREIGN KEY(event) REFERENCES events(id) ON DELETE CASCADE);
                    CREATE TABLE preferences(id INTEGER PRIMARY KEY, value TEXT);
                    PRAGMA user_version=2;
                    COMMIT;
                """)

            if version < 3:
                db.executescript("""
                    BEGIN;
                    CREATE TABLE comparisons(
                        event TEXT PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE,
                        reports TEXT NOT NULL);
                    PRAGMA user_version=3;
                    COMMIT;
                """)

            if version < 4:
                db.executescript("""
                    BEGIN;
                    CREATE TABLE dismissed(event TEXT REFERENCES events(id) ON DELETE CASCADE,
                        face INTEGER, PRIMARY KEY(event,face));
                    CREATE TABLE matches(event TEXT REFERENCES events(id) ON DELETE CASCADE,
                        face INTEGER, name TEXT REFERENCES people(name) ON UPDATE CASCADE ON DELETE CASCADE,
                        PRIMARY KEY(event,face));
                    INSERT INTO matches
                    SELECT e.id, f.key, p.name FROM events e, json_each(e.result,'$.faces') f
                    JOIN people p ON p.name=json_extract(f.value,'$.name');
                    CREATE INDEX matches_by_name ON matches(name);
                    PRAGMA user_version=4;
                    COMMIT;
                """)

            if version < 5:
                db.executescript("""
                    BEGIN;
                    CREATE TABLE IF NOT EXISTS sessions(
                        event TEXT PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE,
                        due REAL NOT NULL, state TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS session_requests(
                        request_id TEXT PRIMARY KEY,
                        event TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE);
                    CREATE INDEX IF NOT EXISTS session_requests_event ON session_requests(event);
                    CREATE INDEX IF NOT EXISTS pending_events ON events(created) WHERE result IS NULL;
                    PRAGMA user_version=5;
                    COMMIT;
                """)

            if version < 6:
                db.executescript("""
                    BEGIN;
                    CREATE TABLE IF NOT EXISTS profiles(id TEXT PRIMARY KEY, config TEXT NOT NULL);
                    PRAGMA user_version=6;
                    COMMIT;
                """)

            if version < 7:
                db.executescript("""
                    BEGIN;
                    ALTER TABLE people ADD COLUMN greeting_name TEXT;
                    PRAGMA user_version=7;
                    COMMIT;
                """)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def usage(self, db):
        used, queued, oldest = db.execute("""
            SELECT total(length(image)), count(*) FILTER(WHERE result IS NULL),
                   min(created) FILTER(WHERE result IS NOT NULL) FROM events
        """).fetchone()
        free = shutil.disk_usage(self.path).free
        return dict(used=int(used), limit=self.limit, queued=queued, free=free,
                    next_expiry=oldest + self.days * 86400 if oldest is not None else None,
                    low_disk=free < 32 * 1024**2, cleanup_failed=self.cleanup_failed)

    def check_disk(self, reserve):
        # Keep room for SQLite journal writes and queued results.
        if shutil.disk_usage(self.path).free < reserve + 32 * 1024**2:
            raise HTTPException(503, "Low disk space. Free storage before capturing more images.")

    def sweep(self):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            before = db.execute("SELECT count(*) FROM events").fetchone()[0]
            self.prune(db, maintenance=True)
            self.media.cleanup(db)
            after = db.execute("SELECT count(*) FROM events").fetchone()[0]
            db.execute("PRAGMA incremental_vacuum(256)")
        self.cleanup_failed = False
        return before - after

    def prune(self, db, reserve=0, *, maintenance=False):
        if not maintenance:
            self.check_disk(reserve)
        db.execute("DELETE FROM events WHERE result IS NOT NULL AND created < ?",
                   (time.time() - self.days * 86400,))
        used = db.execute("SELECT total(length(image)) FROM events").fetchone()[0]
        if used + reserve > self.limit:
            for row in db.execute("""SELECT id,length(image) FROM events
                    WHERE result IS NOT NULL AND image IS NOT NULL ORDER BY created, rowid""").fetchall():
                db.execute("DELETE FROM events WHERE id=?", (row[0],))
                used -= row[1]
                if used + reserve <= self.limit:
                    break
        if not maintenance and used + reserve > self.limit:
            raise HTTPException(503, "Event image budget exhausted")

    def _enqueue(self, db, request_id, source, image):
        if db.execute("SELECT count(*) FROM events WHERE result IS NULL").fetchone()[0] >= 16:
            raise HTTPException(429, "Queue full")
        self.prune(db, len(image or b""))
        key = uuid.uuid4().hex
        db.execute("INSERT INTO events(id,request_id,created,source,image) VALUES(?,?,?,?,?)",
                   (key, request_id, time.time(), source, image))
        return key

    def submit(self, request_id, source, image):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM session_requests WHERE request_id=?", (request_id,)).fetchone():
                raise HTTPException(409, "Request ID belongs to a session")
            existing = db.execute("SELECT id FROM events WHERE request_id=?", (request_id,)).fetchone()
            if existing:
                return existing[0]
            return self._enqueue(db, request_id, source, image)

    def start_session(self, options, allowed=None):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            test = isinstance(options, Profile)
            request = "test-" + uuid.uuid4().hex if test else options.request_id
            profile = None
            if isinstance(options, (ProfileRequest, Profile)):
                profile = options.profile
                saved = db.execute("SELECT config FROM profiles WHERE id=?", (profile,)).fetchone()
                if not saved:
                    raise HTTPException(404, "Recognition profile not found")
                config = Profile.model_validate_json(saved["config"])
                if test and config != options:
                    raise HTTPException(409, "Profile changed. Review the current settings before testing")
                options = config
            camera = options.camera
            if allowed is not None and camera not in allowed:
                raise HTTPException(403, "Camera not allowed")
            existing = db.execute("""SELECT e.id,e.source,e.request_id FROM session_requests r JOIN events e ON e.id=r.event
                                     WHERE r.request_id=?""", (request,)).fetchone()
            if existing and existing["source"] != camera:
                raise HTTPException(409, "Request ID belongs to another camera")
            if not existing:
                if db.execute("SELECT 1 FROM events WHERE request_id=?", (request,)).fetchone():
                    raise HTTPException(409, "Request ID belongs to a single capture")
                existing = db.execute("""SELECT e.id,e.request_id FROM sessions s JOIN events e ON e.id=s.event
                                         WHERE e.source=? AND coalesce(json_extract(s.state,'$.test'),0)=?
                                         """, (camera, test)).fetchone()
                if existing and test:
                    raise HTTPException(409, "A test is already running on this camera")
                if not existing:
                    key = self._enqueue(db, request, camera, None)
                    state = dict(attempts=0, errors=0, aws_searches=0, interval=options.interval,
                                 max_attempts=options.max_attempts, best=None, profile=profile, test=test)
                    db.execute("INSERT INTO sessions VALUES(?,?,?)",
                               (key, time.time() + options.initial_delay, json.dumps(state)))
                    existing = {"id": key, "request_id": request}
                db.execute("INSERT INTO session_requests VALUES(?,?)", (request, existing["id"]))
            canonical, key = existing["request_id"], existing["id"]
            return dict(session_id=key, event_id=key, request_id=canonical, merged=canonical != request)

    def next_job(self):
        with self.db() as db:
            return db.execute("""SELECT e.id,e.source,e.created,e.request_id,s.state,s.due,
                                        CASE WHEN s.event IS NULL THEN e.image END AS image,
                                        coalesce(length(e.image),0) AS image_size
                                 FROM events e LEFT JOIN sessions s ON s.event=e.id
                                 WHERE e.result IS NULL AND (s.due IS NULL OR s.due<=?)
                                 ORDER BY coalesce(s.due,e.created),e.rowid LIMIT 1""", (time.time(),)).fetchone()

    @staticmethod
    def pending(row):
        item = dict(event_id=row["id"], request_id=row["request_id"], status="queued")
        if row["state"]:
            state = json.loads(row["state"])
            if state.get("profile"):
                item["profile"] = state["profile"]
            if state.get("test"):
                item["test"] = True
            item.update(session_id=row["id"], attempts=state["attempts"],
                        max_attempts=state["max_attempts"], next_capture=row["due"])
        return item

    def get(self, key):
        with self.db() as db:
            row = db.execute("""SELECT e.id,e.request_id,e.result,s.state,s.due FROM events e
                                LEFT JOIN sessions s ON s.event=e.id WHERE e.id=?""", (key,)).fetchone()
        if not row:
            raise HTTPException(404, "Unknown event")
        if row["result"]:
            return json.loads(row["result"])
        return self.pending(row)
