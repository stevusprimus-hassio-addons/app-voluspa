import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from botocore.stub import ANY, Stubber

from voluspa.api import Worker, decode
from voluspa.recognition import Engine
from voluspa.rekognition import CloudError, make_client
from voluspa.storage import Store


class RekognitionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "gallery.db", 7, 50)
        self.worker = Worker(self.store, {"provider": "aws"}, None)
        self.worker.engine = Engine()
        self.cloud = self.worker.cloud
        self.client = make_client(dict(aws_access_key_id="placeholder", aws_secret_access_key="placeholder"))
        self.cloud.client = self.client
        self.stub = Stubber(self.client)
        self.stub.activate()
        self.addCleanup(self.stub.deactivate)
        self.addCleanup(self.stub.assert_no_pending_responses)
        self.blank = np.zeros((256, 256, 3), np.uint8)

    def test_blank_and_old_events_stay_local(self):
        with patch.object(self.cloud, "search") as search:
            self.assertEqual(self.worker.analyze(self.blank), ([], []))
            self.worker.analyze(self.blank, local_only=True)
            search.assert_not_called()
        with self.assertRaises(CloudError):
            make_client({})

    def test_ambiguous_and_unknown(self):
        self.cloud.status = "synced"
        self.cloud.collection = "voluspa-test"
        self.cloud.index = {"a": "face1", "b": "face2"}
        refs = {"a": ("first", 0), "b": ("second", 0)}
        box = dict(x=90, y=90, width=80, height=80)
        for values, expected in [([99.9, 99.1], "margin"), ([86], "threshold"),
                                 ([99.9, 84], "accepted"), ([], "empty")]:
            matches = [{"Face": {"FaceId": self.cloud.index[key], "ExternalImageId": key},
                        "Similarity": score} for key, score in zip(refs, values)]
            self.stub.add_response("search_faces_by_image", {"FaceMatches": matches})
            match, _, reason = self.cloud.search(self.blank, box, refs)
            self.assertEqual(reason, expected)
            self.assertEqual(match["name"], "first" if expected == "accepted" else None)

    @unittest.skipUnless(os.getenv("VOLUSPA_TEST_IMAGE"), "Set VOLUSPA_TEST_IMAGE")
    def test_index_group_search_restart_and_delete(self):
        photo = Path(os.environ["VOLUSPA_TEST_IMAGE"]).read_bytes()
        ref = self.worker.enroll("Private Name", photo, ["Private Tag"])["reference_id"]
        self.assertRegex(ref, "^[a-f0-9]{32}$")
        arn = "arn:aws:rekognition:eu-central-1:123456789012:collection/test"
        face = {"FaceId": "12345678-1234-1234-1234-123456789012", "ExternalImageId": ref}
        self.stub.add_response("create_collection", {"CollectionArn": arn}, {"CollectionId": ANY})
        self.stub.add_response("list_faces", {"Faces": []})
        self.stub.add_response("index_faces", {"FaceRecords": [{"Face": face}]},
                               {"CollectionId": ANY, "Image": ANY, "MaxFaces": 1,
                                "ExternalImageId": ref, "QualityFilter": "AUTO"})
        with patch.object(self.client, "index_faces", wraps=self.client.index_faces) as index:
            self.worker.sync_gallery()
            self.assertEqual(self.cloud.status, "synced")
            self.assertRegex(self.cloud.collection, "^voluspa-[a-f0-9]{32}$")
            params = index.call_args.kwargs
            self.assertNotIn("Private", str({k: v for k, v in params.items() if k != "Image"}))
            self.assertEqual(set(params["Image"]), {"Bytes"})
            self.assertLess(decode(params["Image"]["Bytes"]).size, decode(photo).size)
        group = np.hstack([decode(photo)] * 2)
        for _ in range(2):
            self.stub.add_response("search_faces_by_image",
                                   {"FaceMatches": [{"Face": face, "Similarity": 99.87}]},
                                   {"CollectionId": self.cloud.collection, "Image": ANY,
                                    "FaceMatchThreshold": 0., "MaxFaces": 1})
        with patch.object(self.client, "search_faces_by_image", wraps=self.client.search_faces_by_image) as search:
            faces, reports = self.worker.analyze(group)
            self.assertEqual(len(faces), 2)
            self.assertEqual(search.call_count, 2)
            for call in search.call_args_list:
                self.assertLess(decode(call.kwargs["Image"]["Bytes"]).size, group.size / 2)
            self.assertEqual(faces[0]["name"], "Private Name")
            self.assertEqual(reports[0]["scores"][0]["similarity"], .9987)
            self.worker.analyze(group, local_only=True)
            self.assertEqual(search.call_count, 2)
        self.stub.add_client_error("search_faces_by_image", service_error_code="AccessDeniedException")
        key = self.store.submit("fail", "upload", photo)
        with self.store.db() as db:
            row = db.execute("SELECT * FROM events WHERE id=?", (key,)).fetchone()
        self.worker.process(row)
        self.assertEqual(self.store.get(key)["error"], "aws_search_failed")
        self.assertFalse(self.store.get(key)["faces"])
        for delete in (False, True):
            self.stub.add_response("describe_collection", {"CollectionARN": arn})
            self.stub.add_response("list_faces", {"Faces": [face]})
            if delete:
                with self.store.db() as db:
                    db.execute("DELETE FROM refs")
                self.stub.add_response("delete_faces", {"DeletedFaces": [face["FaceId"]]},
                                       {"CollectionId": self.cloud.collection, "FaceIds": [face["FaceId"]]})
            self.worker.sync_gallery()
            self.assertEqual(self.cloud.status, "synced")
            self.assertEqual(len(self.cloud.index), int(not delete))

    def test_collection_id_and_binding(self):
        self.cloud.settings["aws_collection_id"] = "voluspa-home"
        arn = "arn:aws:rekognition:eu-central-1:123456789012:collection/voluspa-home"
        params = {"CollectionId": "voluspa-home"}
        self.stub.add_response("create_collection", {"CollectionArn": arn}, params)
        self.cloud.connect()
        self.cloud.settings["aws_collection_id"] = ""
        self.stub.add_response("describe_collection", {"CollectionARN": arn}, params)
        self.cloud.connect()
        self.assertEqual(self.cloud.collection, "voluspa-home")
        self.cloud.settings["aws_collection_id"] = "other"
        with self.assertRaisesRegex(CloudError, "aws_collection_id_changed"):
            self.cloud.connect()

    def test_collection_collision_and_retry(self):
        for invalid in ("bad name", "bad/id", "a" * 256):
            self.cloud.settings["aws_collection_id"] = invalid
            with self.assertRaisesRegex(CloudError, "invalid_aws_collection_id"):
                self.cloud.connect()
        self.cloud.settings["aws_collection_id"] = "taken"
        self.stub.add_client_error("create_collection", service_error_code="ResourceAlreadyExistsException",
                                   expected_params={"CollectionId": "taken"})
        with self.assertRaisesRegex(CloudError, "aws_collection_id_in_use"):
            self.cloud.connect()
        self.cloud.settings["aws_collection_id"] = "voluspa-new"
        self.stub.add_response("create_collection", {"CollectionArn": "arn:aws:rekognition:eu-central-1:123456789012:collection/voluspa-new"},
                               {"CollectionId": "voluspa-new"})
        self.cloud.connect()
