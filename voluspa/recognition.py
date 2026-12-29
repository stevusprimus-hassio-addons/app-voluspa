"""Local CPU prototype. Use a separate Engine for each worker."""
import cv2
import numpy as np

from .weights import model


def identify(vector, gallery, threshold=0.5, margin=0.05):
    """Compare normalized vectors. Only distinct identities compete for margin."""
    if not 0 <= threshold <= 1 or not 0 <= margin <= 2:
        raise ValueError("Invalid cosine threshold or margin")
    scores = sorted(
        ((max(float(vector @ ref) for ref in refs), person)
         for person, refs in gallery.items() if refs),
        reverse=True,
    )
    if not scores:
        return {"name": None, "similarity": None}
    best, name = scores[0]
    if best < threshold or (len(scores) > 1 and (
        best == scores[1][0] or best - scores[1][0] < margin
    )):
        name = None
    return {"name": name, "similarity": round(max(-1., min(1., best)), 6)}


class Engine:
    def __init__(self):
        self.detector = cv2.FaceDetectorYN.create(model("yunet"), "", (320, 320), 0.85)
        self.encoder = cv2.FaceRecognizerSF.create(model("sface"), "")
        self.gallery = {}

    def extract(self, image):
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
            crop = self.encoder.alignCrop(image, row)
            feature = self.encoder.feature(crop).flatten()
            norm = np.linalg.norm(feature)
            if not np.isfinite(norm) or norm == 0:
                raise ValueError("Invalid face embedding")
            box = dict(x=left, y=top, width=right-left, height=bottom-top)
            yield box, feature / norm

    def enroll(self, name, image):
        faces = list(self.extract(image))
        if len(faces) != 1:
            raise ValueError(f"Expected one reference face, found {len(faces)}")
        self.gallery.setdefault(name, []).append(faces[0][1])

    def recognize(self, image, threshold=0.5, margin=0.05):
        return [{"box": box, **identify(vector, self.gallery, threshold, margin)}
                for box, vector in self.extract(image)]
