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


class Profiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, SUPERVISOR_TOKEN="fake")
        env.start()
        self.addCleanup(env.stop)
        self.key = "x" * 32
        self.events = []
        self.profile = dict(profile="alp600", camera="camera.front", initial_delay=0,
                            interval=2, max_attempts=1)
        self.motion = dict(profile="alp600", request_id="motion")

    def core(self, request):
        if request.method == "GET":
            return httpx.Response(200, content=cv2.imencode(".png", np.zeros((128,128,3), np.uint8))[1].tobytes())
        self.events.append(json.loads(request.content))
        return httpx.Response(200)

    def client(self, allowed=True, ingress=True):
        (self.root / "options.json").write_text(json.dumps({
            "api_key": self.key, "cameras": ["camera.front"] if allowed else []}))
        return TestClient(create_app(self.root, httpx.MockTransport(self.core)),
                          client=("172.30.32.2" if ingress else "127.0.0.1", 1234),
                          headers={"X-Voluspa": "1", "Authorization": "Bearer " + self.key})

    def ready(self, c):
        for _ in range(100):
            if c.get("/ready").is_success:
                return
            time.sleep(.04)
        self.fail("Worker did not start")

    def test_capabilities(self):
        with self.client() as c:
            self.ready(c)
            self.assertEqual(c.post("/ui/profiles", json=self.profile).status_code, 201)
        with self.client(ingress=False) as c:
            self.ready(c)
            url = "/v1/capabilities"
            self.assertEqual(c.get(url, headers={"Authorization": ""}).status_code, 401)
            self.assertEqual(c.get(url).json(), dict(app="voluspa", api_version=1,
                             cameras=["camera.front"], profiles=["alp600"], provider="local"))
        with self.client(allowed=False, ingress=False) as c:
            self.ready(c)
            self.assertEqual(c.get(url).json()["profiles"], [])
            self.assertEqual(c.get(url).json()["cameras"], [])

    def test_management(self):
        with self.client(ingress=False) as c:
            self.assertEqual(c.post("/ui/profiles", json=self.profile).status_code, 403)
        with self.client() as c:
            self.ready(c)
            url = "/ui/profiles"
            self.assertEqual(c.post(url, json=self.profile, headers={"X-Voluspa":"0"}).status_code, 403)
            for key, value in [("profile", "../x"), ("profile", ""), ("interval", 0), ("test", True)]:
                self.assertEqual(c.post(url, json={**self.profile, key:value}).status_code, 422)
            self.assertEqual(c.post(url, json=dict(self.profile, camera="camera.back")).status_code, 403)
            self.assertEqual(c.put(url, json=self.profile).status_code, 404)
            self.assertEqual(c.post(url, json=self.profile).status_code, 201)
            self.assertEqual(c.post(url, json=self.profile).status_code, 409)
            updated = dict(self.profile, interval=4)
            self.assertEqual(c.put(url, json=updated).json(), updated)
            self.assertEqual(c.post(url + "/test", json=self.profile).status_code, 409)
        with self.client(allowed=False) as c:
            self.ready(c)
            self.assertEqual(c.get("/ui/state").json()["profiles"], [updated])
            self.assertEqual(c.post("/v1/sessions", json=self.motion).status_code, 403)
            self.assertEqual(c.post(url + "/test", json=updated).status_code, 403)
            self.assertEqual(c.delete(url + "/alp600").status_code, 200)
            self.assertEqual(c.post("/v1/sessions", json=self.motion).status_code, 404)

    def test_test_and_motion_are_independent(self):
        with self.client() as c:
            self.ready(c)
            c.post("/ui/profiles", json=self.profile)
            for extra in [dict(camera="camera.front"), dict(interval=4), dict(test=True)]:
                self.assertEqual(c.post("/v1/sessions", json={**self.motion, **extra}).status_code, 422)
            test = c.post("/ui/profiles/test", json=self.profile).json()["session_id"]
            live = c.post("/v1/sessions", json=self.motion).json()["session_id"]
            self.assertNotEqual(test, live)
            for _ in range(100):
                if self.events:
                    break
                time.sleep(.04)
            self.assertEqual(len(self.events), 1)
            self.assertEqual(self.events[0]["event_id"], live)
            self.assertEqual(self.events[0]["profile"], "alp600")
            result = c.get("/v1/events/" + test).json()
            self.assertTrue(result["test"])
            self.assertEqual(result["profile"], "alp600")
            self.assertEqual(result["outcome"], "no_face")
            events = {e["event_id"]: e for e in c.get("/ui/state").json()["events"]}
            self.assertEqual(events[test]["delivery"]["status"], "local")

    def test_running_session_keeps_settings(self):
        with self.client() as c:
            self.ready(c)
            saved = dict(self.profile, initial_delay=20, max_attempts=5)
            c.post("/ui/profiles", json=saved)
            test = c.post("/ui/profiles/test", json=saved).json()["session_id"]
            self.assertEqual(c.post("/ui/profiles/test", json=saved).status_code, 409)
            live = c.post("/v1/sessions", json=self.motion).json()["session_id"]
            self.assertNotEqual(test, live)
            self.assertEqual(c.put("/ui/profiles", json=self.profile).status_code, 200)
            self.assertEqual(c.delete("/ui/profiles/alp600").status_code, 200)
            for key in [test, live]:
                progress = c.get("/v1/events/" + key).json()
                self.assertEqual(progress["max_attempts"], 5)
                self.assertEqual(progress["profile"], "alp600")
