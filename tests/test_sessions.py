import json
import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import httpx
import numpy as np
from fastapi.testclient import TestClient

from voluspa.api import Worker, create_app
from voluspa.sessions import SessionRequest, quality
from voluspa.storage import Store


def frame(value):
    return cv2.imencode(".png", np.full((120, 120, 3), value, np.uint8))[1].tobytes()


def face(size, name=None):
    return dict(name=name, box=dict(x=0, y=0, width=size, height=size),
                detection_confidence=98, confidence=95 if name else 30)


class Sessions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "voluspa.db"
        self.store = Store(self.path, 7, 32)
        self.opts = SessionRequest(camera="camera.front", request_id="bell")
        self.worker = Worker(self.store, {}, Mock())
        self.worker.snapshot = Mock(return_value=frame(5))
        self.worker.analyze = Mock(return_value=([], []))

    def test_upgrade_with_pending_single_capture(self):
        key = self.store.submit("existing", "upload", frame(1))
        with self.store.db() as db:
            db.executescript("""
                DROP TABLE sessions;
                DROP TABLE session_requests;
                DROP INDEX pending_events;
                ALTER TABLE people DROP COLUMN greeting_name;
                PRAGMA user_version=4;
            """)
        self.worker.store = upgraded = Store(self.path, 7, 32)
        upgraded.start_session(self.opts)
        self.worker.process(upgraded.next_job())
        self.worker.snapshot.assert_not_called()
        self.assertEqual(upgraded.get(key)["status"], "completed")
        self.assertNotIn("session_id", upgraded.get(key))

    def test_schedule_and_overlap(self):
        with patch("time.time", return_value=1000) as clock:
            first = self.store.start_session(self.opts)
            key = first["event_id"]
            self.assertEqual(self.store.get(key)["next_capture"], 1002)
            self.assertEqual(self.store.start_session(self.opts), first)
            extra = self.opts.model_copy(update={"request_id": "extra", "max_attempts": 1})
            self.assertTrue(self.store.start_session(extra)["merged"])
            self.assertIsNone(self.store.next_job())
            upload = self.store.submit("other", "upload", frame(1))
            self.worker.process(self.store.next_job())
            self.assertEqual(self.store.get(upload)["status"], "completed")
            for i in range(10):
                clock.return_value = 1002 + 2 * i
                self.worker.process(self.store.next_job())
                self.assertIsNone(self.store.next_job())
            result = self.store.get(key)
            self.assertEqual(result["outcome"], "no_face")
            self.assertEqual(result["attempts"], 10)
            self.assertNotIn("image", result)
            self.assertEqual(self.worker.snapshot.call_count, 10)
            self.assertEqual(self.store.start_session(extra)["event_id"], key)
            with self.store.db() as db:
                db.execute("DELETE FROM events WHERE id=?", (key,))
                self.assertEqual(db.execute("SELECT count(*) FROM session_requests").fetchone()[0], 0)

    def test_parallel_requests(self):
        def start(i):
            return self.store.start_session(SessionRequest(camera=f"camera.c{i % 2}", request_id=str(i)))
        with ThreadPoolExecutor(max_workers=6) as pool:
            jobs = list(pool.map(start, range(16)))
        self.assertEqual(len({j["event_id"] for j in jobs}), 2)
        self.assertEqual(sum(not j["merged"] for j in jobs), 2)

    def test_counts_all_aws_searches_when_an_earlier_frame_wins(self):
        key = self.store.start_session(self.opts.model_copy(update={"max_attempts": 3}))["event_id"]
        self.worker.cloud = Mock(search_count=0)
        def analyze(image):
            self.worker.cloud.search_count += 2
            return [face(80), face(40)], [{}, {}]
        self.worker.analyze.side_effect = analyze
        for _ in range(3):
            with patch("time.time", return_value=self.store.get(key)["next_capture"]):
                self.worker.process(self.store.next_job())
            self.worker.cloud = Mock(search_count=0)
        result = self.store.get(key)
        self.assertEqual(result["selected_attempt"], 1)
        self.assertEqual(result["aws_searches"], 6)

    def test_best_unknown_survives_restart_and_failure(self):
        key = self.store.start_session(self.opts.model_copy(update={"max_attempts": 4}))["event_id"]
        self.worker.snapshot.side_effect = [frame(1), frame(2), frame(3), httpx.ReadTimeout("offline")]
        self.worker.analyze.side_effect = [([face(n)], [{"photo": i}])
                                           for i, n in enumerate((30, 90, 50), 1)]
        for i in range(4):
            with patch("time.time", return_value=self.store.get(key)["next_capture"]):
                self.worker.process(self.store.next_job())
            if i == 1:
                self.worker.store = self.store = Store(self.path, 7, 32)
            if i < 3:
                with self.store.db() as db:
                    self.assertIsNone(db.execute("SELECT notify FROM events").fetchone()[0])
                self.assertEqual(self.store.get(key)["status"], "queued")
        result = self.store.get(key)
        self.assertEqual(result["outcome"], "unknown")
        self.assertEqual(result["selected_attempt"], 2)
        self.assertEqual(result["failed_attempts"], 1)
        self.assertEqual(result["faces"], [face(90)])
        self.assertNotIn("reports", result)
        with self.store.db() as db:
            self.assertEqual(db.execute("SELECT image FROM events").fetchone()[0], frame(2))
            self.assertEqual(json.loads(db.execute("SELECT reports FROM comparisons").fetchone()[0]), [{"photo": 2}])
            self.assertEqual(db.execute("SELECT count(*) FROM sessions").fetchone()[0], 0)

    def test_expired_session_never_takes_late_snapshot(self):
        key = self.store.start_session(self.opts)["event_id"]
        with patch("time.time", return_value=time.time() + 100):
            self.worker.process(self.store.next_job())
        self.worker.snapshot.assert_not_called()
        self.assertEqual(self.store.get(key)["error"], "session_expired")

    def test_all_failed(self):
        self.worker.snapshot.side_effect = httpx.ReadTimeout("offline")
        key = self.store.start_session(self.opts.model_copy(update={"max_attempts": 2}))["event_id"]
        for _ in range(2):
            with patch("time.time", return_value=self.store.get(key)["next_capture"]):
                self.worker.process(self.store.next_job())
        result = self.store.get(key)
        self.assertEqual(result["error"], "camera_timeout")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["failed_attempts"], 2)

    def test_storage_pressure_preserves_previous_candidate(self):
        opts = self.opts.model_copy(update={"max_attempts": 2})
        key = self.store.start_session(opts)["event_id"]
        self.worker.analyze.side_effect = [([face(60)], [{}]), ([face(80, "Sam")], [{}])]
        self.worker.snapshot.side_effect = [frame(1), frame(2)]
        with patch("time.time", return_value=self.store.get(key)["next_capture"]):
            self.worker.process(self.store.next_job())
        with patch("time.time", return_value=self.store.get(key)["next_capture"]), patch(
            "voluspa.storage.shutil.disk_usage", return_value=Mock(free=0)
        ):
            self.worker.process(self.store.next_job())
        result = self.store.get(key)
        self.assertEqual(result["outcome"], "unknown")
        self.assertEqual(result["failed_attempts"], 1)
        self.assertEqual(result["selected_attempt"], 1)
        with self.store.db() as db:
            self.assertEqual(db.execute("SELECT image FROM events").fetchone()[0], frame(1))

    def test_quality(self):
        image = np.zeros((120, 120, 3), np.uint8)
        image[::4] = 255
        blurry = cv2.GaussianBlur(image, (13, 13), 4)
        self.assertGreater(quality(image, [face(96)]), quality(blurry, [face(96)]))

    def test_http_and_publication(self):
        events, calls = [], []

        def core(request):
            if request.method == "GET":
                calls.append(request.url.path)
                return httpx.Response(200, content=frame(len(calls)))
            events.append(json.loads(request.content))
            return httpx.Response(200)

        token = "z" * 32
        (self.root / "options.json").write_text(json.dumps({"api_key": token, "cameras": ["camera.front"]}))
        payload = dict(camera="camera.front", request_id="motion", initial_delay=0, interval=1)
        with patch.dict(os.environ, SUPERVISOR_TOKEN="fake"), patch.object(
            Worker, "analyze", side_effect=[([face(95)], [{}]), ([face(35), face(40, "Sam")], [{}, {}])]
        ), TestClient(create_app(self.root, httpx.MockTransport(core))) as c:
            for _ in range(100):
                if c.get("/ready").is_success:
                    break
                time.sleep(.04)
            self.assertEqual(c.post("/v1/sessions", json=payload).status_code, 401)
            c.headers.update({"Authorization": "Bearer " + token})
            for name, value in [("initial_delay", -1), ("interval", 0), ("max_attempts", 61),
                                ("interval", True), ("request_id", "bad id"), ("other", 1)]:
                self.assertEqual(c.post("/v1/sessions", json={**payload, name: value}).status_code, 422)
            self.assertEqual(c.post("/v1/sessions", json=dict(payload, camera="camera.back")).status_code, 403)
            job = c.post("/v1/sessions", json=payload)
            self.assertEqual(job.status_code, 202)
            key = job.json()["session_id"]
            self.assertEqual(c.post("/v1/recognize?request_id=motion&camera=camera.front").status_code, 409)
            for _ in range(100):
                if events:
                    break
                time.sleep(.04)
            self.assertEqual(len(calls), 2)
            result = c.get("/v1/events/" + key).json()
            self.assertEqual(events, [result])
            self.assertEqual(result["outcome"], "recognized")
            self.assertEqual(result["selected_attempt"], 2)
            self.assertEqual(result["faces"][1]["name"], "Sam")
            self.assertEqual(c.post("/v1/sessions", json=payload).json(), job.json())
            with self.store.db() as db:
                self.assertEqual(db.execute("SELECT image FROM events").fetchone()[0], frame(2))
