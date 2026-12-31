"""Local CPU prototype. Use a separate Engine for each worker."""
import cv2
import numpy as np

from .weights import model


def compare(vector, gallery, threshold=0.5, margin=0.05):
    """Rank individual references, then apply the margin across people only."""
    if not 0 <= threshold <= 1 or not 0 <= margin <= 2:
        raise ValueError("Invalid cosine threshold or margin")
    scores = [
        (float(vector @ ref), person, index)
        for person, refs in gallery.items() for index, ref in enumerate(refs)
    ]
    return decide(scores, threshold, margin)


def decide(scores, threshold, margin):
    scores.sort(key=lambda item: item[0], reverse=True)
    name = best = None
    reason = "empty"
    if scores:
        best, person, _ = scores[0]
        other = next((score for score, owner, _ in scores if owner != person), None)
        if best < threshold:
            reason = "threshold"
        elif other is not None and (best == other or best - other < margin):
            reason = "margin"
        else:
            name = person
            reason = "accepted"
    match = {"name": name, "similarity": None if best is None else round(max(-1., min(1., best)), 6)}
    return match, scores, reason


def identify(vector, gallery, threshold=0.5, margin=0.05):
    return compare(vector, gallery, threshold, margin)[0]


class Engine:
    def __init__(self):
        self.detector = cv2.FaceDetectorYN.create(model("yunet"), "", (320, 320), 0.85)
        self.encoder = cv2.FaceRecognizerSF.create(model("sface"), "")
        self.gallery = {}

    def detect(self, image, threshold=.85):
        self.detector.setScoreThreshold(threshold)
        height, width = image.shape[:2]
        scale = min(1., 960 / max(height, width))
        frame = cv2.resize(image, (max(1, round(width * scale)),
                                  max(1, round(height * scale)))) if scale < 1 else image
        h, w = frame.shape[:2]
        self.detector.setInputSize((w, h))
        _, faces = self.detector.detect(frame)
        if faces is None:
            return
        for row in faces:
            row[:14:2] *= width / w
            row[1:14:2] *= height / h
            x, y, bw, bh = row[:4]
            left, top = max(0, round(x)), max(0, round(y))
            right, bottom = min(width, round(x + bw)), min(height, round(y + bh))
            if right <= left or bottom <= top:
                continue
            yield dict(x=left, y=top, width=right-left, height=bottom-top), row

    def embed(self, image, row):
        crop = self.encoder.alignCrop(image, row)
        feature = self.encoder.feature(crop).flatten()
        norm = np.linalg.norm(feature)
        if not np.isfinite(norm) or norm == 0:
            raise ValueError("Invalid face embedding")
        return feature / norm

    def extract(self, image, threshold=.85):
        for box, row in self.detect(image, threshold):
            yield box, self.embed(image, row)

    def enroll(self, name, image):
        faces = list(self.extract(image))
        if len(faces) != 1:
            raise ValueError(f"Expected one reference face, found {len(faces)}")
        self.gallery.setdefault(name, []).append(faces[0][1])

    def recognize(self, image, threshold=0.5, margin=0.05):
        return [{"box": box, **identify(vector, self.gallery, threshold, margin)}
                for box, vector in self.extract(image)]
