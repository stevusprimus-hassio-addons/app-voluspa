import io
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image

from voluspa.api import Worker, create_app, decode
from voluspa.storage import Store
from voluspa.recognition import Engine


class Retention(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root / "voluspa.db", 7, 1)
        (self.root / "options.json").write_text(json.dumps({"api_key":"test-key"*4}))

    def event(self, key, age=0, size=32):
        with self.store.db() as db:
            data = dict(event_id=key, status="completed", source="upload",
                        created=time.time()-age, faces=[{"name":"Sam"},{"name":None}])
            db.execute("INSERT INTO events(id,created,result,image) VALUES(?,?,?,?)",
                       (key,data["created"],json.dumps(data),bytes(size)))
            db.execute("INSERT INTO comparisons VALUES (?,?)", (key,"[]"))

    def test_expiry_retry_and_restore(self):
        self.event("old", 8*86400)
        self.event("new")
        with self.store.db() as db:
            db.execute("INSERT INTO refs VALUES('ref','Sam',?)",(b"kept",))
            db.execute("INSERT INTO reviews VALUES('old',1,'Sam')")
            db.execute("INSERT INTO dismissed VALUES('old',0)")
            db.commit()
            backup = self.root / "copy.db"
            with sqlite3.connect(backup) as copy:
                db.backup(copy)
        worker = Worker(Store(self.store.path,7,1), {}, None)
        with patch.object(worker.store, "sweep", side_effect=sqlite3.OperationalError()):
            self.assertEqual(worker.maintain(),30)
            self.assertTrue(worker.store.cleanup_failed)
        self.assertEqual(worker.maintain(),300)
        with worker.store.db() as db:
            self.assertFalse(worker.store.usage(db)["cleanup_failed"])
            for table in ("reviews","dismissed"):
                self.assertEqual(db.execute("SELECT COUNT(*) FROM "+table).fetchone()[0],0)
            self.assertEqual(db.execute("SELECT event FROM comparisons").fetchone()[0],"new")
            self.assertEqual(db.execute("SELECT image FROM refs").fetchone()[0],b"kept")
        restored = Store(backup,7,1)
        self.assertEqual(restored.get("old")["event_id"],"old")
        self.assertEqual(restored.sweep(),1)
        self.assertEqual(restored.get("new")["event_id"],"new")

    def test_oldest_first_and_low_space(self):
        self.event("recent",5,400000)
        self.event("older",200,400000)
        key = self.store.submit("job","upload",bytes(400000))
        self.assertEqual(self.store.get(key)["status"],"queued")
        with self.assertRaises(HTTPException):
            self.store.get("older")
        with patch("voluspa.storage.shutil.disk_usage") as disk:
            disk.return_value.free = 1024
            with self.assertRaises(HTTPException) as exc:
                self.store.submit("blocked","upload",bytes(400000))
            self.assertEqual(exc.exception.status_code,503)
        self.assertEqual(self.store.get("recent")["event_id"],"recent")
        with self.assertRaises(HTTPException):
            self.store.submit("large","upload",bytes(900000))
        self.assertEqual(self.store.get("recent")["event_id"],"recent")

    def test_orientation(self):
        data=io.BytesIO()
        exif=Image.Exif()
        exif[274]=6
        Image.new("RGB",(150,80)).save(data,"JPEG",exif=exif)
        self.assertEqual(decode(data.getvalue()).shape[:2],(150,80))

    def test_migration_review_and_purge(self):
        self.event("group")
        self.event("other")
        with self.store.db() as db:
            db.execute("INSERT INTO people(name) VALUES('Sam')")
            image = io.BytesIO()
            Image.new("RGB",(80,80)).save(image,"PNG")
            db.execute("INSERT INTO refs VALUES('r','Sam',?)",(image.getvalue(),))
            db.execute("UPDATE events SET result=json_set(result,'$.faces[0].name',null) WHERE id='other'")
            db.executescript("""
                DROP TABLE dismissed;
                DROP TABLE matches;
                ALTER TABLE people DROP COLUMN greeting_name;
                PRAGMA user_version=3;
            """)
        def enroll(engine, name, image):
            engine.gallery[name] = [None]
        with patch.object(Engine, "enroll", enroll), TestClient(create_app(self.root),client=("172.30.32.2",123),
                        headers={"X-Voluspa":"1"}) as c:
            for _ in range(100):
                if c.get("/ready").is_success:
                    break
                time.sleep(.04)
            self.assertEqual(c.get("/ready").status_code,200)
            self.assertEqual(c.post("/ui/dismiss/group/1").status_code,200)
            events = {e["event_id"]:e for e in c.get("/ui/state").json()["events"]}
            self.assertTrue(events["group"]["faces"][1]["dismissed"])
            self.assertEqual(events["group"]["faces"][0]["linked"],"Sam")
            self.assertEqual(c.post("/ui/dismiss/group/1?undo=true").status_code,200)
            self.assertEqual(c.post("/ui/dismiss/group/0").status_code,422)
            self.assertEqual(c.put("/ui/person?name=Sam",json={"name":"Alex"}).status_code,200)
            self.assertEqual(c.request("DELETE","/ui/ref/r?whole=true",json=["other"]).status_code,409)
            self.assertEqual(c.request("DELETE","/ui/ref/r?whole=true",json=["group"]).status_code,200)
            self.assertEqual([e["event_id"] for e in c.get("/ui/state").json()["events"]],["other"])
            self.assertEqual(c.post("/ui/events/delete",json=["other"]).json(),{"removed":1})
