"""Persist one candidate per camera session. Never publish intermediate frames."""
import json
import time

import cv2
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field


class CaptureSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    camera: str = Field(pattern=r"^camera\.[a-z0-9_]+$")
    initial_delay: int = Field(default=2, ge=0, le=60)
    interval: int = Field(default=2, ge=1, le=60)
    max_attempts: int = Field(default=10, ge=1, le=60)


class SessionRequest(CaptureSettings):
    request_id: str = Field(pattern=r"^[a-zA-Z0-9_.:-]{1,128}$")


class Profile(CaptureSettings):
    profile: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,47}$")


class ProfileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    profile: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,47}$")
    request_id: str = Field(pattern=r"^[a-zA-Z0-9_.:-]{1,128}$")


def quality(image, faces):
    """Prefer clear, sizable face crops. Identity similarity is irrelevant."""
    best = 0.
    for face in faces:
        box = face["box"]
        x, y, w, h = (box[k] for k in ("x", "y", "width", "height"))
        gray = cv2.cvtColor(image[y:y+h, x:x+w], cv2.COLOR_BGR2GRAY)
        sample = cv2.resize(gray, (96, 96), interpolation=cv2.INTER_AREA)
        sharpness = cv2.Laplacian(sample, cv2.CV_64F).var()
        score = min(w, h, 320) * face["detection_confidence"] * (1 + sharpness / (sharpness + 100))
        best = max(best, float(score))
    return best


def advance(store, db, row, result, reports, data, score, started, expired):
    """Update the candidate and schedule or finalize atomically with the event."""
    key = row["id"]
    state = json.loads(row["state"])
    best = state["best"]
    # Preserve totals across retries, restarts and selection of an earlier frame.
    if "aws_searches" in state:
        state["aws_searches"] += result["aws_searches"]
    recognized = any(face["name"] for face in result["faces"])
    if not expired:
        state["attempts"] += 1
        if result["faces"] and (recognized or not best or score > best["score"]):
            try:
                store.prune(db, max(0, len(data) - row["image_size"]))
            except HTTPException as error:
                # A decision must never be attached to a different photograph.
                result.update(status="failed", faces=[], error=f"input_{error.status_code}")
                result.pop("image", None)
                recognized = False
            else:
                db.execute("UPDATE events SET image=? WHERE id=?", (data, key))
                best = state["best"] = dict(score=score, result=result, reports=reports,
                                            attempt=state["attempts"], captured=started)
        if result["status"] == "failed":
            state["errors"] += 1
            state["last_error"] = result["error"]
        if not recognized and state["attempts"] < state["max_attempts"]:
            db.execute("UPDATE sessions SET due=?,state=? WHERE event=?",
                       (started + state["interval"], json.dumps(state), key))
            return None

    db.execute("DELETE FROM sessions WHERE event=?", (key,))
    if best:
        result, reports = best["result"], best["reports"]
        result.update(selected_attempt=best["attempt"], captured=best["captured"])
        outcome = "recognized" if recognized else "unknown"
    else:
        reports = []
        result.pop("image", None)
        if expired or state["errors"] == state["attempts"]:
            outcome = "failed"
            result.update(status="failed", error="session_expired" if expired else state["last_error"])
        else:
            outcome = "no_face"
            result.update(status="completed")
            result.pop("error", None)
    result.update(session_id=key, outcome=outcome, attempts=state["attempts"],
                  max_attempts=state["max_attempts"], failed_attempts=state["errors"],
                  expired=expired, elapsed_ms=round(1000 * (time.time() - row["created"])))
    if "aws_searches" in state:
        result["aws_searches"] = state["aws_searches"]
    else:
        # A session started before counters were introduced has an unknown total.
        result.pop("aws_searches", None)
    if state.get("profile"):
        result["profile"] = state["profile"]
    if state.get("test"):
        result["test"] = True
    return result, reports
