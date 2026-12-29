import os
import unittest

import cv2
import numpy as np

from voluspa.recognition import Engine, identify


class Matching(unittest.TestCase):
    query = np.array([1., 0.])

    def test_empty(self):
        self.assertEqual(identify(self.query, {}), {"name": None, "similarity": None})

    def test_person_with_multiple_references(self):
        gallery = {"A": [self.query, self.query], "B": [self.query[::-1]]}
        self.assertEqual(identify(self.query, gallery)["name"], "A")

    def test_ambiguous(self):
        gallery = {"A": [self.query], "B": [np.array([.96, .28])]}
        self.assertIsNone(identify(self.query, gallery)["name"])
        self.assertEqual(identify(self.query, gallery, margin=.01)["name"], "A")
        gallery["B"] = [self.query]
        self.assertIsNone(identify(self.query, gallery, margin=0)["name"])

    def test_unknown(self):
        self.assertIsNone(identify(self.query, {"A": [self.query[::-1]]})["name"])

    def test_threshold(self):
        gallery = {"A": [np.array([.6, .8])]}
        self.assertEqual(identify(self.query, gallery, threshold=.6)["name"], "A")
        self.assertIsNone(identify(self.query, gallery, threshold=.61)["name"])


@unittest.skipUnless(os.getenv("VOLUSPA_TEST_IMAGE"), "Set VOLUSPA_TEST_IMAGE for inference")
class Inference(unittest.TestCase):
    def test_pipeline(self):
        image = cv2.imread(os.environ["VOLUSPA_TEST_IMAGE"])
        self.assertIsNotNone(image)
        engine = Engine()
        blank = np.zeros_like(image)
        self.assertEqual(engine.recognize(blank), [])
        with self.assertRaises(ValueError):
            engine.enroll("empty", blank)
        self.assertIsNone(engine.recognize(image)[0]["name"])
        engine.enroll("sample", image)
        pair = np.hstack([image, image])
        with self.assertRaises(ValueError):
            engine.enroll("group", pair)
        faces = engine.recognize(pair)
        self.assertEqual([face["name"] for face in faces], ["sample", "sample"])
        xs = sorted(face["box"]["x"] for face in faces)
        self.assertAlmostEqual(xs[1] - xs[0], image.shape[1], delta=8)
