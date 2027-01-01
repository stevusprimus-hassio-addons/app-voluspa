import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np

from voluspa.api import Worker
from voluspa.sessions import Profile, SessionRequest
from voluspa.storage import Store


def frame(value):
    return cv2.imencode(".png", np.full((120, 120, 3), value, np.uint8))[1].tobytes()


def detected(size):
    return ([dict(name=None, box=dict(x=0, y=0, width=size, height=size),
                  detection_confidence=99, confidence=None)], [{}])


class NotificationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.store = Store(root / "voluspa.db", 7, 32, notification_images=True)
        self.media = root / "media"
        self.media.mkdir()
        self.store.media.media = self.media
        self.worker = Worker(self.store, {}, Mock())
        self.worker.snapshot = Mock(return_value=frame(123))
        self.worker.analyze = Mock(return_value=detected(80))

    def capture(self, request="door", source="camera.front"):
        key = self.store.submit(request, source, frame(1) if source == "upload" else None)
        self.worker.process(self.store.next_job())
        return self.store.get(key)

    def test_selected_unknown_and_cleanup(self):
        options = SessionRequest(camera="camera.front", request_id="motion", max_attempts=3)
        key = self.store.start_session(options)["event_id"]
        self.worker.snapshot.side_effect = [frame(25), frame(120), frame(210)]
        self.worker.analyze.side_effect = [detected(30), detected(80), detected(40)]
        for _ in range(3):
            self.assertFalse(list(self.media.rglob("*.jpg")))
            with patch("time.time", return_value=self.store.get(key)["next_capture"]):
                self.worker.process(self.store.next_job())
        result = self.store.get(key)
        self.assertEqual(result["selected_attempt"], 2)
        url = result["notification_image"]
        self.assertRegex(url, rf"^/media/local/voluspa-[0-9a-f]{{32}}/{key}\.jpg$")
        file = self.media / url.removeprefix("/media/local/")
        self.assertEqual(int(cv2.imread(str(file))[0,0,0]), 120)
        other = file.with_name("personal.jpg")
        other.write_bytes(b"untouched")
        self.store.sweep()
        self.assertTrue(file.exists())
        os.utime(file, (0, 0))
        self.store.sweep()
        self.assertFalse(file.exists())
        self.assertTrue(other.exists())
        self.assertEqual(self.store.get(key), result)

    def test_disabled_missing_media_and_no_faces(self):
        self.store.media.enabled = False
        self.assertNotIn("notification_image", self.capture())
        self.store.media.enabled = True
        self.assertNotIn("notification_image", self.capture("upload", "upload"))
        self.worker.analyze.return_value = ([], [])
        self.assertNotIn("notification_image", self.capture("empty"))
        self.assertEqual(list(self.media.iterdir()), [])
        self.worker.analyze.return_value = detected(80)
        self.media.rmdir()
        result = self.capture("missing")
        self.assertEqual(result["status"], "completed")
        self.assertNotIn("notification_image", result)

    def test_profile_test_is_private(self):
        p = Profile(profile="test", camera="camera.front", initial_delay=0, max_attempts=1)
        with self.store.db() as db:
            db.execute("INSERT INTO profiles VALUES(?,?)", (p.profile, p.model_dump_json()))
        key = self.store.start_session(p)["event_id"]
        self.worker.process(self.store.next_job())
        self.assertNotIn("notification_image", self.store.get(key))
        self.assertEqual(list(self.media.iterdir()), [])

    def test_deletion_and_disabling_remove_copies(self):
        first = self.capture()
        second = self.capture("second")
        with self.store.db() as db:
            db.execute("DELETE FROM events WHERE id=?", (first["event_id"],))
        self.store.sweep()
        self.assertEqual([p.stem for p in self.media.rglob("*.jpg")], [second["event_id"]])
        self.store.media.enabled = False
        self.store.sweep()
        self.assertEqual(list(self.media.rglob("*.jpg")), [])
