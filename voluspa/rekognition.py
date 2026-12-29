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
        self.index = {}
        self.status = "pending"
        self.rejected = None

    def connect(self):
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
            if info["CollectionARN"] != row["arn"]:
                raise CloudError("aws_collection_mismatch")
            return

        # A failed setup must not lock in a typo or claim an unrelated collection.
        self.collection = requested or "voluspa-" + uuid.uuid4().hex
        try:
            info = self.client.create_collection(CollectionId=self.collection)
        except self.client.exceptions.ResourceAlreadyExistsException:
            raise CloudError("aws_collection_id_in_use") from None
        with self.store.db() as db:
            db.execute("INSERT OR REPLACE INTO aws_gallery VALUES(1,?,?,?)",
                       (self.region, self.collection, info["CollectionArn"]))

    def sync(self, engine, decode):
        """Reconcile on startup and edits. The caller holds the gallery lock."""
        self.rejected = None
        self.connect()
        with self.store.db() as db:
            refs = {row[0] for row in db.execute("SELECT id FROM refs")}
        if len(refs) > 4096:
            raise CloudError("aws_gallery_too_large")
        known, stale = {}, []
        pages = self.client.get_paginator("list_faces").paginate(CollectionId=self.collection)
        for page in pages:
            for face in page["Faces"]:
                ref = face.get("ExternalImageId")
                if not re.fullmatch("[0-9a-f]{32}", ref or ""):
                    raise CloudError("aws_unexpected_reference")
                if ref in refs and ref not in known:
                    known[ref] = face["FaceId"]
                else:
                    stale.append(face["FaceId"])
        for offset in range(0, len(stale), 100):
            batch = stale[offset:offset+100]
            response = self.client.delete_faces(CollectionId=self.collection, FaceIds=batch)
            if set(response.get("DeletedFaces", [])) != set(batch):
                raise CloudError("aws_delete_incomplete")
        for ref in sorted(refs - known.keys()):
            with self.store.db() as db:
                data = db.execute("SELECT image FROM refs WHERE id=?", (ref,)).fetchone()[0]
            image = decode(data)
            boxes = [box for box, _ in engine.detect(image)]
            if len(boxes) != 1:
                raise CloudError("aws_invalid_reference")
            response = self.client.index_faces(
                CollectionId=self.collection, ExternalImageId=ref,
                Image=face_jpeg(image, boxes[0]), MaxFaces=1, QualityFilter="AUTO")
            if len(response["FaceRecords"]) != 1:
                self.rejected = ref
                raise CloudError("aws_reference_rejected")
            known[ref] = response["FaceRecords"][0]["Face"]["FaceId"]
        self.index = known
        self.status = "synced"

    def search(self, image, box, refs):
        if self.status != "synced" or self.index.keys() != refs.keys():
            raise CloudError("aws_gallery_not_synced")
        if not refs:
            return decide([], self.threshold, self.margin)
        response = self.client.search_faces_by_image(
            CollectionId=self.collection, Image=face_jpeg(image, box),
            FaceMatchThreshold=0., MaxFaces=len(refs))
        scores = []
        for match in response["FaceMatches"]:
            face = match["Face"]
            ref = face.get("ExternalImageId")
            if ref not in refs or self.index[ref] != face["FaceId"]:
                raise CloudError("aws_collection_mismatch")
            person, index = refs[ref]
            scores.append((match["Similarity"] / 100, person, index))
        return decide(scores, self.threshold, self.margin)
