# SPDX-License-Identifier: AGPL-3.0-or-later
"""The server and the dependency-free client."""
import json
import threading
import unittest
from unittest import mock

import numpy as np

from diy_inference import client, server


class FakeDetector:
    def detect(self, image):
        return [("person", 0.9, (1.0, 2.0, 3.0, 4.0))]


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.httpd = server._Server(("127.0.0.1", 0), server._Handler)
        self.httpd.detector = FakeDetector()
        self.httpd.model_lock = threading.Lock()
        self.httpd.model = "fixture.onnx"
        self.httpd.device = "CPU"
        self.httpd.token = "secret"
        self.httpd.converter = None
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.shutdown)
        self.addCleanup(self.httpd.server_close)
        self.url = "http://127.0.0.1:%d" % self.httpd.server_address[1]

    def test_health(self):
        self.assertTrue(client.healthy(self.url))
        self.assertTrue(client.healthy(self.url, timeout=0.2))

    def test_infer_and_box_conversion(self):
        found = client.detect(np.zeros((4, 6, 3), np.uint8), url=self.url,
                              token_value="secret")
        self.assertEqual(found, [{"label": "person", "score": 0.9,
                                  "box": [1.0, 2.0, 4.0, 6.0]}])

    def test_token_is_required(self):
        with self.assertRaises(client.InferenceError):
            client.detect(b"\x00" * (2 * 2 * 3), 2, 2, url=self.url, token_value="")
        with self.assertRaises(client.InferenceError):
            client.detect(b"\x00" * (2 * 2 * 3), 2, 2, url=self.url, token_value="wrong")

    def test_short_frame_is_rejected(self):
        with self.assertRaises(client.InferenceError):
            client.detect(b"\x00" * 4, 2, 2, url=self.url, token_value="secret")


class ConverterOptionalTest(unittest.TestCase):
    def test_no_converter_without_a_python(self):
        with mock.patch.dict("os.environ", {"DIY_INFERENCE_CONVERT_PYTHON": ""}):
            self.assertIsNone(server._start_converter(threading.Event()))


if __name__ == "__main__":
    unittest.main()
