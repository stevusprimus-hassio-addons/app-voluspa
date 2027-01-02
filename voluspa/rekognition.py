"""Private, installation-specific Amazon Rekognition collection."""
import re
import uuid

import cv2

from .recognition import decide


class CloudError(Exception):
    """Only non-sensitive, predefined errors may reach the UI."""


def face_jpeg(image, box):
    """Re-encode only the detected region with a small border and no EXIF."""
    x, y, w, h = (box[k] for k in ("x", "y", "width", "height"))
    dx, dy = w // 6, h // 6
    crop = image[max(0, y-dy):y+h+dy, max(0, x-dx):x+w+dx]
    scale = min(1., 1024 / max(crop.shape[:2]))
    if scale < 1:
        crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    ok, encoded = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 95])
    if not ok:
        raise CloudError("crop_failed")
    return {"Bytes": encoded.tobytes()}


def make_client(settings):
    import boto3
    from botocore.config import Config
    region = settings.get("aws_region", "eu-central-1")
    if not settings.get("aws_access_key_id") or not settings.get("aws_secret_access_key"):
        raise CloudError("missing_aws_credentials")
    if not re.fullmatch(r"[a-z]{2}(-[a-z]+)+-[0-9]+", region):
        raise CloudError("invalid_aws_region")
    return boto3.client(
        "rekognition", region_name=region,
        aws_access_key_id=settings["aws_access_key_id"],
        aws_secret_access_key=settings["aws_secret_access_key"],
        aws_session_token=settings.get("aws_session_token") or None,
        config=Config(connect_timeout=3, read_timeout=8, retries={"total_max_attempts": 2},
                      ignore_configured_endpoint_urls=True),
    )


class Rekognition:
    def __init__(self, store, settings):
        self.store = store
        self.settings = settings
        self.region = settings.get("aws_region", "eu-central-1")
        self.threshold = settings.get("aws_threshold", 99.) / 100
        self.margin = settings.get("aws_margin", 2.) / 100
        self.client = None
        self.collection = None
        self.search_count = 0
        self.index = {}
        self.aliases = {}
        self.rebuild_status = None
        self.bound = False
        with self.store.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS aws_aliases(
                ref TEXT PRIMARY KEY REFERENCES refs(id) ON DELETE CASCADE,
                external TEXT UNIQUE NOT NULL)""")
        self.status = "pending"
        self.rejected = None

    def connect(self, *, existing_only=False):
        self.bound = False
        requested = self.settings.get("aws_collection_id") or ""
        if requested and not re.fullmatch(r"[a-zA-Z0-9_.-]{1,255}", requested):
            raise CloudError("invalid_aws_collection_id")
        if self.client is None:
            self.client = make_client(self.settings)
        with self.store.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS aws_gallery(
                id INTEGER PRIMARY KEY, region TEXT, collection TEXT, arn TEXT)""")
            row = db.execute("SELECT * FROM aws_gallery WHERE id=1").fetchone()
        if row and row["arn"]:
            self.collection = row["collection"]
            if self.region != row["region"]:
                raise CloudError("aws_region_changed")
            if requested and requested != self.collection:
                raise CloudError("aws_collection_id_changed")
            info = self.client.describe_collection(CollectionId=self.collection)
            # CreateCollection can omit the "arn:" prefix returned by DescribeCollection.
            if info["CollectionARN"].removeprefix("arn:") != row["arn"].removeprefix("arn:"):
                raise CloudError("aws_collection_mismatch")
            self.bound = True
            return

        if existing_only:
            raise CloudError("aws_collection_not_bound")
        # A failed setup must not lock in a typo or claim an unrelated collection.
        self.collection = requested or "voluspa-" + uuid.uuid4().hex
        try:
            info = self.client.create_collection(CollectionId=self.collection)
        except self.client.exceptions.ResourceAlreadyExistsException:
            raise CloudError("aws_collection_id_in_use") from None
        with self.store.db() as db:
            db.execute("INSERT OR REPLACE INTO aws_gallery VALUES(1,?,?,?)",
                       (self.region, self.collection, info["CollectionArn"]))

        self.bound = True

    def remote_faces(self):
        pages = self.client.get_paginator("list_faces").paginate(CollectionId=self.collection)
        return {face["FaceId"]: face.get("ExternalImageId")
                for page in pages for face in page["Faces"]}

    def delete(self, ids):
        for offset in range(0, len(ids), 100):
            batch = ids[offset:offset+100]
            response = self.client.delete_faces(CollectionId=self.collection, FaceIds=batch)
            if set(response.get("DeletedFaces", [])) != set(batch):
                raise CloudError("aws_delete_incomplete")

    def upload(self, engine, decode, ref, external):
        with self.store.db() as db:
            data = db.execute("SELECT image FROM refs WHERE id=?", (ref,)).fetchone()[0]
        image = decode(data)
        boxes = [box for box, _ in engine.detect(image)]
        if len(boxes) != 1:
            raise CloudError("aws_invalid_reference")
        response = self.client.index_faces(
            CollectionId=self.collection, ExternalImageId=external,
            Image=face_jpeg(image, boxes[0]), MaxFaces=1, QualityFilter="AUTO")
        if len(response["FaceRecords"]) != 1:
            self.rejected = ref
            raise CloudError("aws_reference_rejected")
        return response["FaceRecords"][0]["Face"]["FaceId"]

    def rebuild(self, engine, decode, confirmed):
        """Stage a separate set of UUIDs. Switch ownership before deleting old IDs."""
        self.connect(existing_only=True)
        with self.store.db() as db:
            refs = sorted(row[0] for row in db.execute("SELECT id FROM refs"))
        if refs != confirmed or not refs or len(refs) > 4096:
            raise CloudError("aws_gallery_changed")
        previous = self.remote_faces()
        aliases = {uuid.uuid4().hex: ref for ref in refs}
        self.rejected = None
        staged = {}
        try:
            for external, ref in aliases.items():
                face = self.upload(engine, decode, ref, external)
                if face in previous or face in staged:
                    raise CloudError("aws_duplicate_face_id")
                staged[face] = external
                self.rebuild_status["indexed"] = len(staged)
            if self.remote_faces() != {**previous, **staged}:
                raise CloudError("aws_verification_failed")
            with self.store.db() as db:
                db.execute("DELETE FROM aws_aliases")
                db.executemany("INSERT INTO aws_aliases(external,ref) VALUES(?,?)", aliases.items())
        except Exception:
            # A timed-out IndexFaces request can succeed remotely. Only undo
            # this attempt's new UUIDs, never the existing collection contents.
            current = self.remote_faces()
            self.delete([fid for fid, ext in current.items() if ext in aliases and fid not in previous])
            raise
        self.aliases = aliases
        self.index = {aliases[ext]: fid for fid, ext in staged.items()}
        self.rebuild_status["phase"] = "cleaning"
        self.delete(list(previous))
        if self.remote_faces() != staged:
            raise CloudError("aws_verification_failed")
        self.rebuild_status.update(phase="complete", removed=len(previous))
        self.status = "synced"

    def sync(self, engine, decode):
        """Reconcile on startup and edits. The caller holds the gallery lock."""
        self.rejected = None
        self.connect()
        with self.store.db() as db:
            refs = {row[0] for row in db.execute("SELECT id FROM refs")}
        if len(refs) > 4096:
            raise CloudError("aws_gallery_too_large")
        with self.store.db() as db:
            self.aliases = dict(db.execute("SELECT external,ref FROM aws_aliases"))
        external_ids = {ref: ext for ext, ref in self.aliases.items()}
        known, stale = {}, []
        for face_id, external in self.remote_faces().items():
            if not re.fullmatch("[0-9a-f]{32}", external or ""):
                raise CloudError("aws_unexpected_reference")
            ref = self.aliases.get(external, external)
            if ref in refs and external_ids.get(ref, ref) == external and ref not in known:
                known[ref] = face_id
            else:
                stale.append(face_id)
        self.delete(stale)
        for ref in sorted(refs - known.keys()):
            known[ref] = self.upload(engine, decode, ref, external_ids.get(ref, ref))
        self.index = known
        self.status = "synced"

    def search(self, image, box, refs):
        if self.status != "synced" or self.index.keys() != refs.keys():
            raise CloudError("aws_gallery_not_synced")
        if not refs:
            return decide([], self.threshold, self.margin)
        crop = face_jpeg(image, box)
        self.search_count += 1
        response = self.client.search_faces_by_image(
            CollectionId=self.collection, Image=crop,
            FaceMatchThreshold=0., MaxFaces=len(refs))
        scores = []
        for match in response["FaceMatches"]:
            face = match["Face"]
            external = face.get("ExternalImageId")
            ref = self.aliases.get(external, external)
            if ref not in refs or self.index[ref] != face["FaceId"]:
                raise CloudError("aws_collection_mismatch")
            person, index = refs[ref]
            scores.append((match["Similarity"] / 100, person, index))
        return decide(scores, self.threshold, self.margin)
