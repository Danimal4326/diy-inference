# SPDX-License-Identifier: AGPL-3.0-or-later
"""The server and the dependency-free client."""
import json
import os
import tempfile
import threading
import unittest
from unittest import mock

import numpy as np

from diy_inference import client, server, stats, webui


class FakeDetector:
    def detect(self, image):
        return [("person", 0.9, (1.0, 2.0, 3.0, 4.0))]


class FakeFace:
    def available(self):
        return True

    def detect(self, image):
        return [{"box": [1, 2, 3, 4], "score": 0.9, "landmarks": [0] * 10,
                 "embedding": [0.1] * 128, "sharpness": 12.0}]

    def embed(self, image):
        return [0.2] * 128


class FakeLpr:
    def available(self):
        return True

    def read(self, image):
        return [{"text": "ABC123", "confidence": 0.9, "detection_confidence": 0.9,
                 "ocr_confidence": 0.95, "box": [1, 2, 3, 4]}]

    def meta(self):
        return {"alphabet": ["A"], "pad": "_", "regions": ["Germany"]}

    def fusion_read(self, image):
        return [{"detection_confidence": 0.9, "box": [1, 2, 3, 4],
                 "slots": [[0.9, 0.1]], "region": [1.0]}]


class _Response:
    def __init__(self, body):
        self.body = json.dumps(body).encode()

    def read(self, size=-1):
        return self.body if size is None or size < 0 else self.body[:size]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.httpd = server._Server(("127.0.0.1", 0), server._Handler)
        self.httpd.detector = FakeDetector()
        self.httpd.model_lock = threading.Lock()
        self.httpd.model = "fixture.onnx"
        self.httpd.device = "CPU"
        self.httpd.face = FakeFace()
        self.httpd.lpr = FakeLpr()
        self.httpd.token = "secret"
        self.httpd.converter = None
        self.httpd.bind_host = "127.0.0.1"
        self.httpd.bind_port = self.httpd.server_address[1]
        self.httpd.state_dir = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.httpd.state_dir, True))
        self.httpd.csrf = webui.csrf_token()
        self.httpd.stats = stats.Stats()
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.shutdown)
        self.addCleanup(self.httpd.server_close)
        self.url = "http://127.0.0.1:%d" % self.httpd.server_address[1]

    def test_health(self):
        self.assertTrue(client.healthy(self.url))
        self.assertTrue(client.healthy(self.url, timeout=0.2))
        health = client.health(self.url)
        self.assertEqual(health["service"], "diy-inference")
        self.assertEqual(health["api"], 1)

    def test_health_rejects_a_different_service(self):
        with mock.patch.object(client, "_open", return_value=_Response(
                {"ok": True, "service": "other", "api": 1})):
            self.assertIsNone(client.health(self.url))

    def test_discover_returns_the_first_compatible_url(self):
        with mock.patch.object(client, "health", side_effect=[None, {"ok": True}]):
            found = client.discover(("http://one", "http://two"))
        self.assertEqual(found, ("http://two", {"ok": True}))

    def test_health_rejects_an_unknown_api(self):
        for api in (2, True):
            with mock.patch.object(client, "_open", return_value=_Response(
                    {"ok": True, "service": "diy-inference", "api": api})):
                self.assertIsNone(client.health(self.url))

    def test_health_rejects_a_non_boolean_ok(self):
        with mock.patch.object(client, "_open", return_value=_Response(
                {"ok": "false", "service": "diy-inference", "api": 1})):
            self.assertIsNone(client.health(self.url))

    def test_health_catches_a_non_http_listener(self):
        from http.client import BadStatusLine
        with mock.patch.object(client, "_open", side_effect=BadStatusLine("SSH")):
            self.assertIsNone(client.health(self.url))

    def test_discover_tries_the_configured_url_first(self):
        seen = []
        def health(url, _timeout):
            seen.append(url)
            return {"ok": True} if url == "http://remote:8090" else None
        with mock.patch.dict("os.environ", {"DIY_INFERENCE_URL": "http://remote:8090"}), \
                mock.patch.object(client, "health", side_effect=health):
            self.assertEqual(client.discover(("http://one",)),
                             ("http://remote:8090", {"ok": True}))
        self.assertEqual(seen, ["http://remote:8090"])

    def test_token_file_is_used(self):
        with tempfile.TemporaryDirectory() as d:
            path = d + "/token"
            with open(path, "w", encoding="utf-8") as f:
                f.write("file-secret\n")
            with mock.patch.dict("os.environ", {"DIY_INFERENCE_TOKEN_FILE": path}, clear=True):
                self.assertEqual(client.token(), "file-secret")

    def test_token_is_sent_only_to_the_configured_url(self):
        seen = {}
        def fake_open(req, _timeout):
            seen[req.full_url] = req.get_header("Authorization")
            return _Response({"detections": []})
        with mock.patch.dict("os.environ", {
                "DIY_INFERENCE_URL": "http://remote:8090",
                "DIY_INFERENCE_TOKEN": "secret"}, clear=True), \
                mock.patch.object(client, "_open", side_effect=fake_open):
            client.detect(b"\0" * 12, 2, 2, url="http://inference:8090")
            client.detect(b"\0" * 12, 2, 2, url="http://remote:8090")
        self.assertIsNone(seen["http://inference:8090/infer"])
        self.assertEqual(seen["http://remote:8090/infer"], "Bearer secret")

    def test_an_explicit_empty_token_does_not_fall_back_to_the_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = d + "/token"
            with open(path, "w", encoding="utf-8") as f:
                f.write("file-secret\n")
            seen = {}
            def fake_open(req, _timeout):
                seen[req.full_url] = req.get_header("Authorization")
                return _Response({"detections": []})
            with mock.patch.dict("os.environ", {"DIY_INFERENCE_TOKEN_FILE": path}, clear=True), \
                    mock.patch.object(client, "_open", side_effect=fake_open):
                client.detect(b"\0" * 12, 2, 2, token_value="")
        self.assertIsNone(seen["http://127.0.0.1:8090/infer"])

    def test_infer_and_box_conversion(self):
        found = client.detect(np.zeros((4, 6, 3), np.uint8), url=self.url,
                              token_value="secret")
        self.assertEqual(found, [{"label": "person", "score": 0.9,
                                  "box": [1.0, 2.0, 4.0, 6.0]}])
        self.assertEqual(self.httpd.stats.snapshot()["requests"], 1)

    def test_face_and_lpr_endpoints(self):
        from urllib import request
        frame = np.zeros((2, 2, 3), dtype=np.uint8).tobytes()

        def post(path):
            req = request.Request(
                self.url + path, method="POST", data=frame,
                headers={"Authorization": "Bearer secret", "X-Frame-Width": "2",
                         "X-Frame-Height": "2", "X-Frame-Format": "rgb24"})
            with request.urlopen(req, timeout=2) as resp:
                return json.loads(resp.read())

        faces = post("/faces")
        self.assertEqual(faces["faces"][0]["score"], 0.9)
        self.assertEqual(len(post("/face-embed")["embedding"]), 128)
        plates = post("/lpr")
        self.assertEqual(plates["plates"][0]["text"], "ABC123")
        fusion = post("/lpr-fusion")
        self.assertEqual(len(fusion["plates"][0]["slots"]), 1)
        req = request.Request(self.url + "/lpr/meta",
                              headers={"Authorization": "Bearer secret"})
        with request.urlopen(req, timeout=2) as resp:
            self.assertEqual(json.loads(resp.read())["pad"], "_")

    def test_console_and_status(self):
        with __import__("urllib.request", fromlist=["urlopen"]).urlopen(
                self.url + "/", timeout=2) as resp:
            page = resp.read().decode()
        self.assertIn("diy-inference", page)
        self.assertIn(self.httpd.csrf, page)
        with __import__("urllib.request", fromlist=["urlopen"]).urlopen(
                self.url + "/api/status", timeout=2) as resp:
            body = json.loads(resp.read())
        self.assertEqual(body["service"], "diy-inference")
        self.assertEqual(body["inference"]["requests"], 0)

    def test_control_rejects_a_missing_csrf_token(self):
        from urllib import error, request
        req = request.Request(self.url + "/api/control", method="POST",
                              data=b'{"action":"restart"}',
                              headers={"Content-Type": "application/json"})
        with self.assertRaises(error.HTTPError) as caught:
            request.urlopen(req, timeout=2)
        self.assertEqual(caught.exception.code, 403)

    def test_control_requires_the_api_token_when_set(self):
        from urllib import error, request
        req = request.Request(self.url + "/api/control", method="POST",
                              data=b'{"action":"unknown"}',
                              headers={"Content-Type": "application/json",
                                       "X-CSRF-Token": self.httpd.csrf})
        with self.assertRaises(error.HTTPError) as caught:
            request.urlopen(req, timeout=2)
        self.assertEqual(caught.exception.code, 401)

    def test_reboot_control_needs_confirmation(self):
        code, body = webui.control(self.httpd, {"action": "reboot"})
        self.assertEqual(code, 400)
        self.assertIn("confirm", body["error"])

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
