"""Short-lived Companion App attachments in Home Assistant's local media source."""
import logging
import os
import re
import secrets
import time
from pathlib import Path

import cv2

LOG = logging.getLogger("uvicorn.error")
TTL = 3600
IMAGE = re.compile(r"[0-9a-f]{32}\.jpg")


class NotificationImages:
    def __init__(self, data, enabled, media=Path("/media")):
        self.enabled = enabled
        self.media = media
        self.identity = data / "notification-id"

    def directory(self, create=False):
        if not self.identity.exists():
            if not create:
                return None
            self.identity.write_text(secrets.token_hex(16))
        key = self.identity.read_text()
        if not re.fullmatch("[0-9a-f]{32}", key):
            raise OSError("Invalid media directory ID")
        directory = self.media / ("voluspa-" + key)
        if create:
            directory.mkdir(exist_ok=True)
        return directory

    def attach(self, db, result, decode):
        if not (self.enabled and result["source"].startswith("camera.") and
                result["faces"] and result["status"] == "completed" and
                not result.get("test") and not result.get("expired")):
            return
        try:
            # The last attempt can differ from the selected unknown picture.
            key = result["event_id"]
            filename = key + ".jpg"
            if not IMAGE.fullmatch(filename):
                return
            data = db.execute("SELECT image FROM events WHERE id=?", (key,)).fetchone()[0]
            frame = decode(data)
            if max(frame.shape[:2]) > 1280:
                scale = 1280 / max(frame.shape[:2])
                frame = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            ok, jpeg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if not ok:
                raise OSError("JPEG encoding failed")
            directory = self.directory(create=True)
            fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                tmp = filename + ".tmp"
                with os.fdopen(os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644, dir_fd=fd), "wb") as file:
                    file.write(jpeg.tobytes())
                os.replace(tmp, filename, src_dir_fd=fd, dst_dir_fd=fd)
            finally:
                os.close(fd)
            result["notification_image"] = f"/media/local/{directory.name}/{filename}"
            result["notification_image_expires"] = int(time.time()) + TTL
        except Exception as exc:
            # A missing/full media mount must not suppress the recognition event.
            LOG.warning("Notification picture unavailable (%s)", type(exc).__name__)

    def cleanup(self, db):
        try:
            directory = self.directory()
            if directory is None or not directory.exists():
                return
            fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                cutoff = time.time() - TTL
                for name in os.listdir(fd):
                    filename = name.removesuffix(".tmp")
                    if not IMAGE.fullmatch(filename):
                        continue
                    if (not self.enabled or name != filename or
                            os.stat(name, dir_fd=fd, follow_symlinks=False).st_mtime <= cutoff or
                            not db.execute("SELECT 1 FROM events WHERE id=?", (filename[:-4],)).fetchone()):
                        os.unlink(name, dir_fd=fd)
            finally:
                os.close(fd)
        except OSError as exc:
            LOG.warning("Notification picture cleanup failed (%s)", type(exc).__name__)
