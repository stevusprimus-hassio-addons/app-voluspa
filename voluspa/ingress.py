"""Private management routes for the Home Assistant ingress proxy."""
import json
import re
import socket
import time
from pathlib import Path

import cv2
import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator, model_validator

from .sessions import Profile

# Ask Core for entity IDs only. Camera attributes can contain access tokens.
CAMERA_TEMPLATE = """{{ [
    states.camera | map(attribute='entity_id') | list,
    (states.binary_sensor | list + states.event | list + states.input_button | list)
        | map(attribute='entity_id') | list,
    states.camera | selectattr('state','eq','unavailable') | map(attribute='entity_id') | list
] | to_json }}"""


class Display(BaseModel):
    low: int = Field(20, ge=0, le=99)
    high: int = Field(80, ge=1, le=100)
    red: str = Field("#e94343", pattern="^#[0-9a-fA-F]{6}$")
    orange: str = Field("#ff941a", pattern="^#[0-9a-fA-F]{6}$")
    green: str = Field("#18b978", pattern="^#[0-9a-fA-F]{6}$")

    @model_validator(mode="after")
    def check_range(self):
        if self.low >= self.high:
            raise ValueError("Invalid thresholds")
        return self


class Person(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    tags: list[str] = Field(default_factory=list, max_length=30)
    greeting_name: str | None = Field(default=None, max_length=80)

    @field_validator("greeting_name")
    @classmethod
    def clean_greeting(cls, value):
        value = value.strip() if value else None
        if value and not value.isprintable():
            raise ValueError("Use a single line for the greeting name")
        return value or None


def install(app: FastAPI, worker, ready, decode):
    store = worker.store
    dist = Path(__file__).parent / "ui" / "dist"

    @app.middleware("http")
    async def restrict(request: Request, call_next):
        path = request.url.path
        if not path.startswith("/v1/") and path not in ("/health", "/ready"):
            if not request.client or request.client.host != "172.30.32.2":
                return Response(status_code=403)
            if request.method != "GET" and request.headers.get("x-voluspa") != "1":
                return Response(status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.post("/ui/profiles", status_code=201)
    @app.put("/ui/profiles")
    def save_profile(request: Request, profile: Profile):
        if profile.camera not in worker.settings.get("cameras", []):
            raise HTTPException(403, "Camera not allowed")
        with store.db() as db:
            if request.method == "POST":
                if not db.execute("INSERT OR IGNORE INTO profiles VALUES(?,?)",
                                  (profile.profile, profile.model_dump_json())).rowcount:
                    raise HTTPException(409, "That profile ID is already in use")
            elif not db.execute("UPDATE profiles SET config=? WHERE id=?",
                                (profile.model_dump_json(), profile.profile)).rowcount:
                raise HTTPException(404, "Profile no longer exists")
        return profile

    @app.delete("/ui/profiles/{key}")
    def delete_profile(key: str):
        with store.db() as db:
            if not db.execute("DELETE FROM profiles WHERE id=?", (key,)).rowcount:
                raise HTTPException(404, "Profile no longer exists")
        return {"removed": key}

    @app.post("/ui/profiles/test", status_code=202)
    def test_profile(options: Profile):
        ready()
        if not worker.client:
            raise HTTPException(503, "Core unavailable")
        return store.start_session(options, worker.settings.get("cameras", []))

    @app.get("/ui/cameras")
    def cameras():
        ready()
        if not worker.client:
            raise HTTPException(503, "Home Assistant is not connected")
        try:
            response = worker.client.post("template", json={"template": CAMERA_TEMPLATE})
            cameras, triggers, unavailable = response.raise_for_status().json()
            for ids, domain in ((cameras, "camera"), (triggers, "(binary_sensor|event|input_button)"),
                                (unavailable, "camera")):
                if not isinstance(ids, list) or not all(
                    isinstance(item, str) and re.fullmatch(domain + r"\.[a-z0-9_]+", item) for item in ids
                ):
                    raise ValueError
        except (httpx.HTTPError, ValueError, TypeError):
            raise HTTPException(502, "Could not read cameras from Home Assistant") from None
        return dict(host=socket.gethostname(), cameras=sorted(cameras),
                    triggers=sorted(triggers), unavailable=unavailable)

    @app.get("/")
    def index():
        return FileResponse(dist / "index.html")

    app.mount("/assets", StaticFiles(directory=dist / "assets", check_dir=False))

    @app.get("/ui/state")
    def state():
        ready()
        with store.db() as db:
            db.execute("BEGIN")
            usage = store.usage(db)
            profiles = [json.loads(row[0]) for row in db.execute("SELECT config FROM profiles ORDER BY id")]
            people = {r["name"]: dict(name=r["name"], greeting_name=r["greeting_name"], tags=json.loads(r["tags"]), refs=[])
                      for r in db.execute("SELECT * FROM people ORDER BY name COLLATE NOCASE")}
            for row in db.execute("SELECT id,name FROM refs ORDER BY rowid DESC"):
                people[row["name"]]["refs"].append(row["id"])
            pref = db.execute("SELECT value FROM preferences WHERE id=1").fetchone()
            rows = db.execute("""SELECT id,request_id,source,created,result,notify,attempts,s.state,s.due
                                 FROM events LEFT JOIN sessions s ON s.event=events.id
                                 ORDER BY created DESC""").fetchall()
            dismissed = set(map(tuple, db.execute("SELECT event,face FROM dismissed")))
            matched = {(r[0], r[1]): r[2] for r in db.execute("SELECT * FROM matches")}
            reviewed = {(r[0], r[1]): r[2] for r in db.execute("SELECT * FROM reviews")}
        events = []
        for row in rows:
            item = json.loads(row["result"]) if row["result"] else dict(
                **store.pending(row), source=row["source"], created=row["created"], faces=[])
            if row["notify"] is not None:
                delivery = "retrying" if row["attempts"] else "pending"
            elif row["attempts"]:
                delivery = "delivered"
            else:
                delivery = "processing" if not row["result"] else "local"
            item["delivery"] = dict(status=delivery, attempts=row["attempts"], next_try=row["notify"])
            for i, face in enumerate(item["faces"]):
                key = (row["id"], i)
                face["assigned"] = reviewed.get(key)
                face["linked"] = reviewed.get(key) or matched.get(key)
                face["dismissed"] = key in dismissed
            events.append(item)
        return dict(events=events, profiles=profiles, usage=usage, people=list(people.values()),
                    display=json.loads(pref[0]) if pref else Display().model_dump(),
                    cameras=worker.settings.get("cameras", []), days=store.days,
                    notification_images=store.media.enabled,
                    storage=store.limit // 1024**2,
                    provider="aws" if worker.cloud else "local", detection=worker.detection,
                    cloud=dict(status=worker.cloud.status, region=worker.cloud.region,
                               bound=worker.cloud.bound, rebuild=worker.cloud.rebuild_status,
                               collection=worker.cloud.collection, rejected=worker.cloud.rejected) if worker.cloud else None,
                    threshold=worker.cloud.threshold if worker.cloud else worker.settings.get("threshold", .5))

    @app.post("/ui/aws/rebuild", status_code=202)
    def rebuild(collection: str, refs: list[str]):
        ready()
        worker.request_rebuild(collection, refs)
        return {"status": "queued"}

    @app.post("/ui/event/{key}/retry", status_code=202)
    def retry_delivery(key: str):
        ready()
        if not worker.client:
            raise HTTPException(503, "Home Assistant is disconnected")
        # Only advance an existing backoff. The single worker owns all sends.
        now = time.time()
        with store.db() as db:
            changed = db.execute(
                "UPDATE events SET notify=? WHERE id=? AND attempts>0 AND notify>? AND result IS NOT NULL",
                (now, key, now))
            if not changed.rowcount:
                raise HTTPException(409, "This event is no longer waiting for a retry")
        return {"status": "queued"}

    @app.put("/ui/display")
    def display(value: Display):
        with store.db() as db:
            db.execute("INSERT OR REPLACE INTO preferences VALUES(1,?)", (value.model_dump_json(),))

    def image(table, key):
        with store.db() as db:
            row = db.execute(f"SELECT image FROM {table} WHERE id=?", (key,)).fetchone()
        if not row or not row[0]:
            raise HTTPException(404, "Image unavailable")
        return decode(row[0])

    @app.get("/ui/comparisons/{key}")
    def comparisons(key: str):
        ready()
        event = store.get(key)
        with store.db() as db:
            saved = db.execute("SELECT reports FROM comparisons WHERE event=?", (key,)).fetchone()
        if saved:
            return dict(original=True, reports=json.loads(saved[0]))
        # Earlier releases only saved the winning score. Never change the event
        # or associate another face by detector position alone.
        _, current = worker.analyze(image("events", key), local_only=True)
        reports = [next((r for r in current if r["box"] == face["box"]), None)
                   for face in event.get("faces", [])]
        return dict(original=False, reports=reports)

    @app.get("/ui/image/{kind}/{key}")
    def photo(kind: str, key: str, thumb: bool = False):
        frame = image("refs" if kind == "ref" else "events", key)
        if thumb and max(frame.shape[:2]) > 460:
            scale = 460 / max(frame.shape[:2])
            frame = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        return Response(cv2.imencode(".jpg", frame)[1].tobytes(), media_type="image/jpeg")

    @app.post("/ui/dismiss/{key}/{index}")
    def dismiss(key: str, index: int, undo: bool = False):
        with store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT result FROM events WHERE id=?", (key,)).fetchone()
            faces = json.loads(row[0])["faces"] if row and row[0] else []
            if not 0 <= index < len(faces) or faces[index]["name"]:
                raise HTTPException(422, "Select an unknown face")
            if db.execute("SELECT 1 FROM reviews WHERE event=? AND face=?", (key,index)).fetchone():
                raise HTTPException(409, "Face already assigned")
            if undo:
                db.execute("DELETE FROM dismissed WHERE event=? AND face=?", (key,index))
            else:
                db.execute("INSERT OR IGNORE INTO dismissed VALUES (?,?)", (key,index))

    @app.post("/ui/cleanup")
    def cleanup():
        return {"removed": store.sweep()}

    @app.post("/ui/events/delete")
    def delete_selected(keys: list[str]):
        if not 1 <= len(keys) <= 500:
            raise HTTPException(422, "Select 1 to 500 events")
        with store.db() as db:
            count = db.executemany("DELETE FROM events WHERE id=? AND result IS NOT NULL",
                                   [(key,) for key in set(keys)]).rowcount
            store.media.cleanup(db)
        return {"removed": count}

    @app.post("/ui/assign/{key}/{index}")
    def assign(key: str, index: int, person: Person):
        ready()
        faces = store.get(key).get("faces", [])
        if not 0 <= index < len(faces) or faces[index]["name"]:
            raise HTTPException(422, "Select an unknown face")
        box = faces[index]["box"]
        frame = image("events", key)
        x, y, w, h = (box[k] for k in ("x", "y", "width", "height"))
        crop = frame[max(0, y-h//3):y+h+h//3, max(0, x-w//3):x+w+w//3]
        return worker.enroll(person.name, cv2.imencode(".png", crop)[1].tobytes(),
                             person.tags, (key, index), greeting_name=person.greeting_name)

    @app.put("/ui/person")
    def update(name: str, person: Person):
        ready()
        new = person.name.strip()
        with worker.lock, store.db() as db:
            if name not in worker.engine.gallery:
                raise HTTPException(404, "Person unavailable")
            if not new or (name != new and new in worker.engine.gallery):
                raise HTTPException(409, "Choose a unique name")
            db.execute("UPDATE people SET name=? WHERE name=?", (new, name))
            if "tags" in person.model_fields_set:
                db.execute("UPDATE people SET tags=? WHERE name=?", (json.dumps(person.tags), new))
            if "greeting_name" in person.model_fields_set:
                db.execute("UPDATE people SET greeting_name=? WHERE name=?", (person.greeting_name, new))
            db.execute("UPDATE refs SET name=? WHERE name=?", (new, name))
            db.execute("UPDATE reviews SET name=? WHERE name=?", (new, name))
            db.commit()
            worker.engine.gallery[new] = worker.engine.gallery.pop(name)

    @app.delete("/ui/ref/{key}")
    def remove(key: str, whole: bool = False, purge: list[str] | None = None):
        ready()
        with worker.lock, store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT name FROM refs WHERE id=?", (key,)).fetchone()
            if not row:
                raise HTTPException(404, "Reference unavailable")
            name = row[0]
            ids = [r[0] for r in db.execute("SELECT id FROM refs WHERE name=? ORDER BY rowid", (name,))]
            if whole or len(ids) == 1:
                if purge is not None:
                    linked = {r[0] for r in db.execute("""
                        SELECT event FROM matches WHERE name=?
                        UNION SELECT event FROM reviews WHERE name=?""", (name, name))}
                    if set(purge) != linked:
                        raise HTTPException(409, "Linked events changed. Refresh and retry.")
                    db.executemany("DELETE FROM events WHERE id=?", [(k,) for k in linked])
                    store.media.cleanup(db)
                db.execute("INSERT OR IGNORE INTO dismissed SELECT event,face FROM reviews WHERE name=?", (name,))
                db.execute("DELETE FROM refs WHERE name=?", (name,))
                db.execute("DELETE FROM people WHERE name=?", (name,))
                db.execute("DELETE FROM reviews WHERE name=?", (name,))
                db.commit()
                worker.engine.gallery.pop(name)
            else:
                db.execute("DELETE FROM refs WHERE id=?", (key,))
                db.commit()
                worker.engine.gallery[name].pop(ids.index(key))
            worker.gallery_changed()

    @app.delete("/ui/event/{key}")
    def delete_event(key: str):
        with store.db() as db:
            db.execute("DELETE FROM events WHERE id=? AND result IS NOT NULL", (key,))
            store.media.cleanup(db)
