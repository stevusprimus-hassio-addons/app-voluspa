"""One local SQLite database. Images share transactions with their metadata."""
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager

from fastapi import HTTPException


class Store:
    def __init__(self, path, days, mb):
        self.path = path
        self.days = days
        self.limit = mb * 1024**2
        with self.db() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 3:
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

    def prune(self, db, reserve=0):
        db.execute("DELETE FROM events WHERE result IS NOT NULL AND created < ?",
                   (time.time() - self.days * 86400,))
        used = db.execute("SELECT total(length(image)) FROM events").fetchone()[0]
        if used + reserve > self.limit:
            for row in db.execute("""SELECT id,length(image) FROM events
                    WHERE result IS NOT NULL AND image IS NOT NULL ORDER BY created""").fetchall():
                db.execute("DELETE FROM events WHERE id=?", (row[0],))
                used -= row[1]
                if used + reserve <= self.limit:
                    break
        if used + reserve > self.limit:
            raise HTTPException(503, "Event image budget exhausted")

    def submit(self, request_id, source, image):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT id FROM events WHERE request_id=?", (request_id,)).fetchone()
            if existing:
                return existing[0]
            if db.execute("SELECT count(*) FROM events WHERE result IS NULL").fetchone()[0] >= 16:
                raise HTTPException(429, "Queue full")
            self.prune(db, len(image or b""))
            key = uuid.uuid4().hex
            db.execute("INSERT INTO events(id,request_id,created,source,image) VALUES(?,?,?,?,?)",
                       (key, request_id, time.time(), source, image))
            return key

    def get(self, key):
        with self.db() as db:
            row = db.execute("SELECT result,request_id FROM events WHERE id=?", (key,)).fetchone()
        if not row:
            raise HTTPException(404, "Unknown event")
        if row["result"]:
            return json.loads(row["result"])
        return dict(event_id=key, request_id=row["request_id"], status="queued")
