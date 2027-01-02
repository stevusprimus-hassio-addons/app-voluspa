import io
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from pathlib import Path

import cv2
import httpx
import numpy as np
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from PIL import Image, ImageOps

from .recognition import Engine, compare
from .storage import Store
from .sessions import ProfileRequest, SessionRequest, advance, quality
from .rekognition import Rekognition, CloudError

LIMIT = 8 * 1024**2
LOG = logging.getLogger("uvicorn.error")


def decode(data):
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG", "PNG"]) as im:
            if min(im.size) < 32 or im.width * im.height > 12000000 or max(im.size) > 8192:
                raise HTTPException(422, "Unsupported image dimensions")
            return cv2.cvtColor(np.asarray(ImageOps.exif_transpose(im).convert("RGB")),
                                cv2.COLOR_RGB2BGR)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as err:
        raise HTTPException(422, "Invalid JPEG or PNG") from err


async def upload(request):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > LIMIT:
            raise HTTPException(413, "Maximum upload is 8 MiB")
        data.extend(chunk)
    await run_in_threadpool(decode, data)
    return bytes(data)


class Worker:
    def __init__(self, store, settings, client):
        self.store = store
        self.settings = settings
        self.client = client
        self.ready = threading.Event()
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.cloud = Rekognition(store, settings) if settings.get("provider") == "aws" else None
        self.detection = settings.get("detection_threshold", .85)
        self.next_sync = 0.
        self.rebuild_request = None

    def request_rebuild(self, collection, refs):
        if not self.cloud:
            raise HTTPException(409, "AWS recognition is disabled")
        if not self.lock.acquire(blocking=False):
            raise HTTPException(409, "Gallery busy. Try again shortly.")
        try:
            if self.rebuild_request is not None or not self.cloud.bound or collection != self.cloud.collection:
                raise HTTPException(409, "Collection unavailable or already rebuilding")
            with self.store.db() as db:
                current = sorted(row[0] for row in db.execute("SELECT id FROM refs"))
            if not current or sorted(refs) != current:
                raise HTTPException(409, "Gallery empty or changed. Refresh and retry.")
            self.cloud.rebuild_status = dict(phase="queued", indexed=0, total=len(current))
            self.rebuild_request = current
        finally:
            self.lock.release()

    def rebuild_gallery(self):
        with self.lock:
            self.cloud.status = "rebuilding"
            progress = self.cloud.rebuild_status
            progress["phase"] = "indexing"
            try:
                self.cloud.rebuild(self.engine, decode, self.rebuild_request)
            except Exception as exc:
                reason = str(exc) if isinstance(exc, CloudError) else "aws_rebuild_failed"
                LOG.warning("Rekognition rebuild failed (%s)", type(exc).__name__)
                progress.update(phase="failed", error=reason)
                # Reconcile against the last committed mapping before serving results.
                self.cloud.status = "pending"
                self.next_sync = 0.
            finally:
                self.rebuild_request = None

    def gallery_changed(self):
        if self.cloud:
            self.cloud.status = "pending"
            self.next_sync = time.monotonic() + .5

    def sync_gallery(self):
        with self.lock:
            self.cloud.status = "syncing"
            try:
                self.cloud.sync(self.engine, decode)
            except Exception as exc:
                self.cloud.status = str(exc) if isinstance(exc, CloudError) else "aws_sync_failed"
                LOG.warning("Rekognition sync failed (%s)", type(exc).__name__)
                self.next_sync = (float("inf") if isinstance(exc, CloudError)
                                  else time.monotonic() + 300)

    def enroll(self, name, data, tags=None, review=None, greeting_name=None):
        if not name.strip() or len(name) > 80:
            raise HTTPException(422, "Invalid name")
        key = uuid.uuid4().hex
        with self.lock:
            faces = list(self.engine.extract(decode(data)))
            if len(faces) != 1:
                raise HTTPException(422, "Exactly one face required")
            with self.store.db() as db:
                # Adding a photo must never change an existing person's automation tags.
                db.execute("INSERT OR IGNORE INTO people(name,tags,greeting_name) VALUES(?,?,?)",
                           (name.strip(), json.dumps(tags or []), greeting_name))
                if review:
                    db.execute("DELETE FROM dismissed WHERE event=? AND face=?", review)
                    if not db.execute("SELECT 1 FROM events WHERE id=?", (review[0],)).fetchone():
                        raise HTTPException(404, "Event expired")
                    if not db.execute("INSERT OR IGNORE INTO reviews VALUES(?,?,?)",
                                      (*review, name.strip())).rowcount:
                        raise HTTPException(409, "Face already reviewed")
                db.execute("INSERT INTO refs VALUES(?,?,?)", (key, name.strip(), data))
            self.engine.gallery.setdefault(name.strip(), []).append(faces[0][1])
            self.gallery_changed()
        return {"reference_id": key}

    def snapshot(self, camera):
        if not self.client or camera not in self.settings.get("cameras", []):
            raise HTTPException(403)
        data = bytearray()
        with self.client.stream("GET", f"camera_proxy/{camera}") as response:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                if len(data) + len(chunk) > LIMIT:
                    raise HTTPException(413)
                data.extend(chunk)
        return bytes(data)

    def analyze(self, image, *, local_only=False):
        """Keep private reference scores separate from the public event."""
        faces, reports = [], []
        threshold = self.settings.get("threshold", .5)
        margin = self.settings.get("margin", .05)
        cloud = None if local_only else self.cloud
        if cloud:
            threshold, margin = cloud.threshold, cloud.margin
        with self.lock:
            ids = defaultdict(list)
            with self.store.db() as db:
                people = {p["name"]: p for p in db.execute("SELECT name,greeting_name,tags FROM people")}
                for row in db.execute("SELECT id,name FROM refs ORDER BY rowid"):
                    ids[row["name"]].append(row["id"])
            refs = {ref: (name, i) for name, keys in ids.items() for i, ref in enumerate(keys)}
            detection = .85 if local_only else self.detection
            for box, row in self.engine.detect(image, detection):
                if cloud:
                    try:
                        match, scores, reason = cloud.search(image, box, refs)
                    except CloudError:
                        raise
                    except Exception as exc:
                        LOG.warning("Rekognition search failed (%s)", type(exc).__name__)
                        raise CloudError("aws_search_failed") from None
                else:
                    vector = self.engine.embed(image, row)
                    match, scores, reason = compare(vector, self.engine.gallery, threshold, margin)
                score = match["similarity"]
                confidence = None if score is None else (
                    round(100 * score, 2) if cloud else round(100 * max(0, score)))
                # Only the accepted identity may supply metadata, never the closest candidate.
                person = people.get(match["name"])
                faces.append(dict(box=box, confidence=confidence,
                                  tags=json.loads(person["tags"]) if person else [],
                                  greeting_name=(person["greeting_name"] or person["name"]) if person else None,
                                  detection_confidence=round(float(row[-1]) * 100, 2), **match))
                reports.append(dict(box=box, provider="aws" if cloud else "local", reason=reason, threshold=threshold, margin=margin,
                                    scores=[dict(ref=ids[person][index], name=person,
                                                 photo=index + 1, similarity=round(value, 6))
                                            for value, person, index in scores]))
        return faces, reports

    def process(self, row):
        start = time.monotonic()
        result = dict(schema_version=1, provider="aws" if self.cloud else "local", event_id=row["id"], source=row["source"],
                      request_id=row["request_id"], created=row["created"], faces=[])
        started = time.time()
        # Only the single capture worker performs cloud searches.
        searches_before = self.cloud.search_count if self.cloud else 0
        session = row["state"] is not None
        expired = session and started > row["due"] + 30
        reports, data, score = [], None, 0.
        try:
            if expired:
                result.update(status="failed", error="session_expired")
            else:
                data = None if session else row["image"]
                if data is None:
                    data = self.snapshot(row["source"])
                    if not session:
                        with self.store.db() as db:
                            self.store.prune(db, len(data))
                            db.execute("UPDATE events SET image=? WHERE id=?", (data, row["id"]))
                image = decode(data)
                faces, reports = self.analyze(image)
                if session and faces:
                    score = quality(image, faces)
                result.update(status="completed", faces=faces,
                              image=dict(width=image.shape[1], height=image.shape[0]))
        except CloudError as error:
            result.update(status="failed", error=str(error))
        except httpx.TimeoutException:
            result.update(status="failed", error="camera_timeout")
        except httpx.HTTPError:
            result.update(status="failed", error="camera_unavailable")
        except HTTPException as error:
            result.update(status="failed", error=f"input_{error.status_code}")
        except Exception:
            LOG.exception("Inference failed")
            result.update(status="failed", error="inference_failed")
        result["aws_searches"] = self.cloud.search_count - searches_before if self.cloud else 0
        result["duration_ms"] = round((time.monotonic() - start) * 1000)
        with self.store.db() as db:
            if session:
                db.execute("BEGIN IMMEDIATE")
                final = advance(self.store, db, row, result, reports, data, score, started, expired)
                if final is None:
                    return
                result, reports = final
            if result["status"] == "completed" and reports:
                for i, face in enumerate(result["faces"]):
                    if face["name"]:
                        db.execute("INSERT INTO matches SELECT ?,?,name FROM people WHERE name=?",
                                   (row["id"], i, face["name"]))
                db.execute("INSERT OR REPLACE INTO comparisons VALUES (?,?)",
                           (row["id"], json.dumps(reports)))
            self.store.media.attach(db, result, decode)
            db.execute("UPDATE events SET result=?,notify=? WHERE id=?",
                       (json.dumps(result), time.time() if self.client and not result.get("test") else None, row["id"]))

    def publish(self, row):
        retry = None
        try:
            self.client.post("events/voluspa_result", json=json.loads(row["result"])).raise_for_status()
        except httpx.HTTPError:
            LOG.warning("Core event delivery failed, retry scheduled")
            retry = time.time() + min(300, 2 ** min(row["attempts"], 9))
        with self.store.db() as db:
            db.execute("UPDATE events SET notify=?,attempts=attempts+1 WHERE id=?", (retry, row["id"]))

    def maintain(self):
        try:
            self.store.sweep()
            return 300
        except (sqlite3.OperationalError, OSError):
            self.store.cleanup_failed = True
            LOG.warning("Event cleanup failed. Retrying in 30 seconds.")
            return 30

    def run(self):
        self.engine = Engine()
        with self.store.db() as db:
            for row in db.execute("SELECT * FROM refs ORDER BY rowid"):
                self.engine.enroll(row["name"], decode(row["image"]))
        sweep = time.monotonic() + self.maintain()
        self.ready.set()
        try:
            while not self.stop.is_set():
                if self.rebuild_request is not None:
                    self.rebuild_gallery()
                if self.cloud and self.cloud.status != "synced" and time.monotonic() >= self.next_sync:
                    self.sync_gallery()
                if time.monotonic() >= sweep:
                    sweep = time.monotonic() + self.maintain()
                try:
                    job = self.store.next_job()
                    if job:
                        self.process(job)
                    # Camera storage may prune a pending notification. Fetch only
                    # after processing so a removed event is not sent from memory.
                    notice = None
                    if self.client:
                        with self.store.db() as db:
                            notice = db.execute(
                                "SELECT id,result,attempts FROM events WHERE notify<=? ORDER BY notify LIMIT 1",
                                (time.time(),)).fetchone()
                    if notice:
                        self.publish(notice)
                except sqlite3.OperationalError:
                    LOG.warning("Event storage unavailable. Retrying in 30 seconds.")
                    self.stop.wait(30)
                    continue
                if not job and not notice:
                    self.stop.wait(.1)
        finally:
            self.ready.clear()


def create_app(directory=None, transport=None):
    root = Path(directory or os.getenv("VOLUSPA_DATA", "/data"))
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    file = root / "options.json"
    settings = json.loads(file.read_text()) if file.exists() else {}
    key = settings.get("api_key") or os.getenv("VOLUSPA_API_KEY", "")
    if len(key) < 24 or not key.isascii() or not key.isprintable():
        raise RuntimeError("Configure api_key with at least 24 printable ASCII characters")
    store = Store(root / "voluspa.db", settings.get("retention_days", 7), settings.get("storage_mb", 512),
                  settings.get("notification_images") is True)
    token = os.getenv("SUPERVISOR_TOKEN")
    client = httpx.Client(base_url="http://supervisor/core/api/", trust_env=False,
                          headers={"Authorization": f"Bearer {token}"}, timeout=8,
                          transport=transport) if token else None
    worker = Worker(store, settings, client)
    thread = threading.Thread(target=worker.run, daemon=True)

    @asynccontextmanager
    async def lifespan(app):
        thread.start()
        try:
            yield
        finally:
            worker.stop.set()
            thread.join(18)
            if client:
                client.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    def health():
        if not thread.is_alive():
            raise HTTPException(503, "Worker stopped")
        return {"status": "alive"}

    @app.get("/ready")
    def ready():
        if not worker.ready.is_set():
            raise HTTPException(503, "Worker unavailable")
        return {"status": "ready"}

    async def auth(request: Request):
        if request.client and request.client.host == "172.30.32.2" and request.headers.get("x-voluspa") == "1":
            return ready()
        if not secrets.compare_digest(request.headers.get("authorization", "").encode(),
                                      f"Bearer {key}".encode()):
            raise HTTPException(401, "Invalid API key")
        ready()

    @app.get("/v1/capabilities", dependencies=[Depends(auth)])
    def capabilities():
        cameras = settings.get("cameras", [])
        with store.db() as db:
            profiles = [row["id"] for row in db.execute("SELECT id,config FROM profiles ORDER BY id")
                        if json.loads(row["config"])["camera"] in cameras]
        return dict(app="voluspa", api_version=1, cameras=cameras, profiles=profiles,
                    provider="aws" if worker.cloud else "local")

    @app.post("/v1/references", dependencies=[Depends(auth)], status_code=201)
    async def reference(request: Request, name: str):
        return await run_in_threadpool(worker.enroll, name, await upload(request))

    @app.post("/v1/sessions", dependencies=[Depends(auth)], status_code=202)
    def start_session(options: SessionRequest | ProfileRequest):
        if not client:
            raise HTTPException(503, "Core unavailable")
        return store.start_session(options, settings.get("cameras", []))

    @app.post("/v1/recognize", dependencies=[Depends(auth)], status_code=202)
    async def recognize(request: Request, request_id: str, camera: str | None = None):
        if not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", request_id):
            raise HTTPException(422, "Invalid request ID")
        if camera is not None:
            if not re.fullmatch(r"camera\.[a-z0-9_]+", camera) or camera not in settings.get("cameras", []):
                raise HTTPException(403, "Camera not allowed")
            if not client:
                raise HTTPException(503, "Core unavailable")
            data = None
        else:
            data = await upload(request)
        event_id = await run_in_threadpool(store.submit, request_id, camera or "upload", data)
        return dict(event_id=event_id, request_id=request_id)

    @app.get("/v1/events/{event_id}", dependencies=[Depends(auth)])
    def result(event_id: str):
        return store.get(event_id)

    from .ingress import install
    install(app, worker, ready, decode)
    return app
