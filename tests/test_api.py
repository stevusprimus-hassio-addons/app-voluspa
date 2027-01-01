import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import httpx
import numpy as np
from fastapi.testclient import TestClient

from voluspa.api import create_app
from voluspa.storage import Store


def until(fn):
    for _ in range(150):
        value = fn()
        if value:
            return value
        time.sleep(.04)
    raise AssertionError("Timed out")


class API(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        key = "test" * 8
        self.headers = {"Authorization": f"Bearer {key}"}
        (self.root / "options.json").write_text(json.dumps({
            "api_key": key, "cameras": ["camera.door", "camera.timeout"]}))
        self.blank = cv2.imencode(".jpg", np.zeros((128, 128, 3), np.uint8))[1].tobytes()
        self.events = []
        self.calls = []
        env = patch.dict(os.environ, SUPERVISOR_TOKEN="fake")
        env.start()
        self.addCleanup(env.stop)

    def core(self, request):
        self.assertEqual(request.headers["Authorization"], "Bearer fake")
        if request.method == "GET":
            self.calls.append(request.url.path)
            if request.url.path.endswith("timeout"):
                raise httpx.ReadTimeout("timeout")
            return httpx.Response(200, content=self.blank)
        self.assertEqual(request.url.path, "/core/api/events/voluspa_result")
        self.events.append(json.loads(request.content))
        return httpx.Response(503 if len(self.events) == 1 else 200)

    def client(self):
        return TestClient(create_app(self.root, httpx.MockTransport(self.core)), headers=self.headers)

    def test_camera(self):
        with self.client() as c:
            until(lambda: c.get("/ready").is_success)
            self.assertEqual(c.get("/health").status_code, 200)
            url = "/v1/recognize?request_id=a&camera=camera.door"
            self.assertEqual(c.post(url, headers={"Authorization": "bad"}).status_code, 401)
            self.assertEqual(c.post(url.replace("door", "other")).status_code, 403)
            res = c.post(url)
            self.assertEqual(res.status_code, 202)
            self.assertEqual(res.json(), c.post(url).json())
            until(lambda: len(self.events) == 2)
            self.assertEqual(self.events[0], self.events[1])
            self.assertEqual(self.calls, ["/core/api/camera_proxy/camera.door"])
            self.assertEqual(self.events[0]["faces"], [])
            self.assertEqual(self.events[0]["status"], "completed")
            c.post("/v1/recognize?request_id=b&camera=camera.timeout")
            until(lambda: len(self.events) == 3)
            self.assertEqual(self.events[-1]["error"], "camera_timeout")

    def test_camera_discovery(self):
        requests = []
        def core(request):
            requests.append(request.url.path)
            self.assertEqual(request.headers["Authorization"], "Bearer fake")
            self.assertEqual(request.url.path, "/core/api/template")
            self.assertIn("states.camera", json.loads(request.content)["template"])
            if len(requests) == 1:
                return httpx.Response(200, json=[["camera.yard", "camera.door"],
                                                 ["event.ring", "input_button.demo", "binary_sensor.bell"],
                                                 ["camera.yard"]])
            if len(requests) == 2:
                return httpx.Response(200, json=[["camera.door\nsecret"], [], []])
            return httpx.Response(503, text="private core error")

        with patch("voluspa.ingress.socket.gethostname", return_value="local-voluspa"), TestClient(
            create_app(self.root, httpx.MockTransport(core)), client=("172.30.32.2", 1234)
        ) as c:
            until(lambda: c.get("/ready").is_success)
            self.assertEqual(c.get("/ui/cameras").json(), {
                "host": "local-voluspa", "cameras": ["camera.door", "camera.yard"],
                "triggers": ["binary_sensor.bell", "event.ring", "input_button.demo"],
                "unavailable": ["camera.yard"]})
            self.assertEqual(c.post("/v1/recognize?request_id=a&camera=camera.yard",
                                    headers={"X-Voluspa": "1"}).status_code, 403)
            for _ in range(2):
                result = c.get("/ui/cameras")
                self.assertEqual(result.status_code, 502)
                self.assertNotIn("secret", result.text)
                self.assertNotIn("private core error", result.text)
            self.assertEqual(len(requests), 3)

    def test_camera_storage_eviction_cancels_pending_delivery(self):
        options = self.root / "options.json"
        settings = json.loads(options.read_text())
        settings["storage_mb"] = 1
        options.write_text(json.dumps(settings))
        store = Store(self.root / "voluspa.db", 7, 1)
        old = store.submit("old", "upload", self.blank)
        with store.db() as db:
            db.execute("UPDATE events SET image=zeroblob(?),result=?,notify=0 WHERE id=?",
                       (store.limit, json.dumps({"event_id": old}), old))
        new = store.submit("new", "camera.door", None)
        with self.client() as c:
            until(lambda: self.events)
            self.assertEqual(self.events[0]["event_id"], new)
            self.assertEqual(c.get("/v1/events/" + old).status_code, 404)

    def test_delivery_recovers_after_restart(self):
        def ingress():
            return TestClient(create_app(self.root, httpx.MockTransport(self.core)),
                              client=("172.30.32.2", 1234), headers={"X-Voluspa": "1"})

        with ingress() as c:
            until(lambda: c.get("/ready").is_success)
            job = c.post("/v1/recognize?request_id=bell&camera=camera.door").json()
            until(lambda: c.get("/ui/state").json()["events"][0]["delivery"]["status"] == "retrying")
            info = c.get("/ui/state").json()["events"][0]
            self.assertEqual(info["request_id"], "bell")
            self.assertEqual(info["delivery"]["attempts"], 1)
            self.assertIsNotNone(info["delivery"]["next_try"])
        with ingress() as c:
            until(lambda: c.get("/ready").is_success)
            until(lambda: c.get("/ui/state").json()["events"][0]["delivery"]["status"] == "delivered")
            info = c.get("/ui/state").json()["events"][0]
            self.assertEqual(info["delivery"], {"status": "delivered", "attempts": 2, "next_try": None})
            self.assertEqual(self.calls, ["/core/api/camera_proxy/camera.door"])
            self.assertEqual(len(self.events), 2)
            self.assertEqual(self.events[0], self.events[1])
            self.assertEqual(self.events[1], c.get("/v1/events/" + job["event_id"]).json())
            self.assertNotIn("delivery", self.events[0])

    def test_expedite_delivery_only_while_waiting(self):
        with TestClient(create_app(self.root, httpx.MockTransport(self.core)),
                        client=("172.30.32.2", 1234), headers={"X-Voluspa": "1"}) as c:
            until(lambda: c.get("/ready").is_success)
            job = c.post("/v1/recognize?request_id=retry&camera=camera.door").json()
            url = "/ui/event/" + job["event_id"] + "/retry"
            until(lambda: c.get("/ui/state").json()["events"][0]["delivery"]["status"] == "retrying")
            self.assertEqual(c.post(url, headers={"X-Voluspa": "0"}).status_code, 403)
            self.assertEqual(c.post(url).status_code, 202)
            self.assertEqual(c.post(url).status_code, 409)
            until(lambda: c.get("/ui/state").json()["events"][0]["delivery"]["status"] == "delivered")
            self.assertEqual(c.post(url).status_code, 409)
            self.assertEqual(len(self.calls), 1)
            self.assertEqual(len(self.events), 2)
            self.assertEqual(self.events[0], self.events[1])

    def test_invalid(self):
        with self.client() as c:
            until(lambda: c.get("/ready").is_success)
            self.assertEqual(c.post("/v1/recognize?request_id=a", content=b"bad").status_code, 422)
            self.assertEqual(c.post("/v1/references?name=X", content=self.blank).status_code, 422)

    @unittest.skipUnless(os.getenv("VOLUSPA_TEST_IMAGE"), "Set VOLUSPA_TEST_IMAGE")
    def test_restart(self):
        image = Path(os.environ["VOLUSPA_TEST_IMAGE"]).read_bytes()
        with self.client() as c:
            until(lambda: c.get("/ready").is_success)
            self.assertEqual(c.post("/v1/references?name=Test", content=image).status_code, 201)
        with self.client() as c:
            until(lambda: c.get("/ready").is_success)
            key = c.post("/v1/recognize?request_id=test", content=image).json()["event_id"]
            until(lambda: self.events)
            result = c.get("/v1/events/" + key).json()
            self.assertEqual(result["faces"][0]["name"], "Test")
            self.assertEqual(result["faces"][0]["confidence"], 100)

    @unittest.skipUnless(os.getenv("VOLUSPA_TEST_IMAGE"), "Set VOLUSPA_TEST_IMAGE")
    def test_metadata_snapshot_survives_edits_and_retry(self):
        image = Path(os.environ["VOLUSPA_TEST_IMAGE"]).read_bytes()
        with TestClient(create_app(self.root, httpx.MockTransport(self.core)),
                        client=("172.30.32.2", 1234), headers={"X-Voluspa": "1"}) as c:
            until(lambda: c.get("/ready").is_success)
            self.assertEqual(c.post("/v1/references?name=Alex%20Example", content=image).status_code, 201)
            url = "/ui/person?name=Alex%20Example"
            data = dict(name="Alex Example", tags=["Greet", "DoorOpen"], greeting_name="Alex")
            for invalid in ["x"*81, "two\nlines"]:
                self.assertEqual(c.put(url, json=dict(data, greeting_name=invalid)).status_code, 422)
            self.assertEqual(c.put(url, json=data).status_code, 200)
            job = c.post("/v1/recognize?request_id=first", content=image).json()
            until(lambda: self.events)
            face = self.events[0]["faces"][0]
            self.assertEqual(face["tags"], data["tags"])
            self.assertEqual(face["greeting_name"], "Alex")
            self.assertEqual(c.put(url, json=dict(data, tags=[], greeting_name=" ")).status_code, 200)
            until(lambda: len(self.events) >= 2)
            self.assertEqual(self.events[0], self.events[1])
            self.assertEqual(self.events[0], c.get("/v1/events/" + job["event_id"]).json())
            c.post("/v1/recognize?request_id=second", content=image)
            until(lambda: len(self.events) >= 3)
            self.assertEqual(self.events[2]["faces"][0]["greeting_name"], data["name"])
            self.assertEqual(self.events[2]["faces"][0]["tags"], [])

    def test_retention(self):
        store = Store(self.root / "test.db", 7, 1)
        key = store.submit("first", "upload", self.blank)
        with store.db() as db:
            db.execute("UPDATE events SET created=0")
            store.prune(db)
            self.assertEqual(db.execute("SELECT id FROM events").fetchone()[0], key)
            db.execute("UPDATE events SET result='{}'")
            store.prune(db)
            self.assertIsNone(db.execute("SELECT id FROM events").fetchone())

    def test_ingress_boundary(self):
        with self.client() as c:
            self.assertEqual(c.get("/ui/state", headers={"X-Forwarded-For": "172.30.32.2"}).status_code, 403)
            self.assertEqual(c.get("/ui/cameras").status_code, 403)
            self.assertEqual(c.get("/").status_code, 403)
        with TestClient(create_app(self.root), client=("172.30.32.2", 1234)) as c:
            until(lambda: c.get("/ready").is_success)
            self.assertEqual(c.put("/ui/display", json={}).status_code, 403)
            c.headers["X-Voluspa"] = "1"
            self.assertEqual(c.put("/ui/display", json={"high": 10}).status_code, 422)
            self.assertEqual(c.put("/ui/display", json={"low": 15}).status_code, 200)
            state = c.get("/ui/state").json()
            self.assertEqual(state["display"]["low"], 15)
            self.assertNotIn("api_key", state)

    @unittest.skipUnless(os.getenv("VOLUSPA_TEST_IMAGE"), "Set VOLUSPA_TEST_IMAGE")
    def test_review(self):
        image = Path(os.environ["VOLUSPA_TEST_IMAGE"]).read_bytes()
        with TestClient(create_app(self.root, httpx.MockTransport(self.core)),
                        client=("172.30.32.2", 1234), headers={"X-Voluspa": "1"}) as c:
            until(lambda: c.get("/ready").is_success)
            key = c.post("/v1/recognize?request_id=review", content=image).json()["event_id"]
            until(lambda: self.events)
            url = f"/ui/assign/{key}/0"
            self.assertEqual(self.events[0]["faces"][0]["tags"], [])
            self.assertIsNone(self.events[0]["faces"][0]["greeting_name"])
            other = c.post("/v1/recognize?request_id=other", content=image).json()["event_id"]
            until(lambda: c.get("/v1/events/" + other).json()["status"] == "completed")
            data = {"name": "Sample", "tags": ["test"], "greeting_name": " Sam "}
            response = c.post(url, json=data)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(c.post(url, json=data).status_code, 409)
            self.assertEqual(c.get("/ui/state").json()["people"][0]["greeting_name"], "Sam")
            self.assertIsNone(c.get("/v1/events/" + key).json()["faces"][0]["greeting_name"])
            c.delete("/ui/event/" + key)
            stale = dict(data, tags=["DoorOpen"], greeting_name="Different")
            self.assertEqual(c.post(f"/ui/assign/{other}/0", json=stale).status_code, 200)
            c.delete("/ui/event/" + other)
            self.assertEqual(c.put("/ui/person?name=Sample", json={"name": "New"}).status_code, 200)
            state = c.get("/ui/state").json()
            self.assertFalse(state["events"])
            profile = state["people"][0]
            self.assertEqual(profile["tags"], ["test"])
            self.assertEqual(profile["greeting_name"], "Sam")
            self.assertEqual(profile["name"], "New")
            self.assertEqual(len(profile["refs"]), 2)
            for ref in profile["refs"]:
                self.assertEqual(c.get("/ui/image/ref/"+ref).status_code, 200)
                self.assertEqual(c.delete("/ui/ref/"+ref).status_code, 200)
            self.assertFalse(c.get("/ui/state").json()["people"])

    @unittest.skipUnless(os.getenv("VOLUSPA_TEST_IMAGE"), "Set VOLUSPA_TEST_IMAGE")
    def test_comparison_history(self):
        image = Path(os.environ["VOLUSPA_TEST_IMAGE"]).read_bytes()
        with TestClient(create_app(self.root, httpx.MockTransport(self.core)),
                        client=("172.30.32.2", 1234), headers={"X-Voluspa": "1"}) as c:
            until(lambda: c.get("/ready").is_success)
            for name in ("One", "One", "Two"):
                self.assertEqual(c.post("/v1/references?name="+name, content=image).status_code, 201)
            key = c.post("/v1/recognize?request_id=rank", content=image).json()["event_id"]
            until(lambda: self.events)
            self.assertNotIn("scores", self.events[0]["faces"][0])
            self.assertIsNone(self.events[0]["faces"][0]["name"])
            path = "/ui/comparisons/"+key
            saved = c.get(path).json()
            self.assertTrue(saved["original"])
            report = saved["reports"][0]
            self.assertEqual(report["reason"], "margin")
            self.assertEqual([r["photo"] for r in report["scores"]], [1, 2, 1])
            c.delete("/ui/ref/"+report["scores"][-1]["ref"])
            self.assertEqual(c.get(path).json(), saved)
            import sqlite3
            with sqlite3.connect(self.root / "voluspa.db") as db:
                db.execute("DELETE FROM comparisons WHERE event=?", (key,))
            live = c.get(path).json()
            self.assertFalse(live["original"])
            self.assertEqual(live["reports"][0]["reason"], "accepted")
            self.assertEqual(len(live["reports"][0]["scores"]), 2)
            self.assertIsNone(c.get("/v1/events/"+key).json()["faces"][0]["name"])

    def test_ingress_rebuild_requires_aws_and_ui(self):
        path = "/ui/aws/rebuild?collection=voluspa-test"
        with self.client() as c:
            self.assertEqual(c.post(path, json=["a"]).status_code, 403)
        with TestClient(create_app(self.root), client=("172.30.32.2", 1234)) as c:
            until(lambda: c.get("/ready").is_success)
            self.assertEqual(c.post(path, json=["a"]).status_code, 403)
            self.assertEqual(c.post(path, headers={"X-Voluspa":"1"}, json=["a"]).status_code, 409)
