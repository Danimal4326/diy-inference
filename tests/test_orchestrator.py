# SPDX-License-Identifier: AGPL-3.0-or-later
"""Report shape and environment prefixes for the orchestrator agent."""
import json
import os
import tempfile
import types
import unittest
from unittest import mock

from diy_inference import model_selection, orchestrator, stats


class PayloadTest(unittest.TestCase):
    def setUp(self):
        self.server = types.SimpleNamespace(
            model="/models/yolov9-s-320.onnx",
            device="CPUExecutionProvider",
            converter=None,
            state_dir="/tmp",
            bind_host="127.0.0.1",
            bind_port=8092,
            stats=stats.Stats(),
        )

    def test_payload_shape(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            body = orchestrator.payload(self.server)
        self.assertEqual(body["schema"], "diy.info/v1")
        self.assertEqual(body["kind"], "diy-inference")
        self.assertEqual(body["instance"]["health"], "ok")
        self.assertEqual(body["instance"]["address"], "http://127.0.0.1:8092")
        states = {s["key"]: s for s in body["states"]}
        self.assertEqual(states["face"]["value"], "unavailable")
        self.assertEqual(states["lpr"]["value"], "unavailable")
        with mock.patch.dict(os.environ, {"DIY_INFERENCE_ADVERTISE_URL": "https://infer.example/"}, clear=True):
            body = orchestrator.payload(self.server)
        self.assertEqual(body["instance"]["address"], "https://infer.example")
        self.assertIn("inference.requests", {m["key"] for m in body["metrics"]})
        self.assertEqual(body["capabilities"], [])

    def test_payload_reports_face_and_lpr_availability(self):
        class Service:
            def available(self):
                return True
        self.server.face = Service()
        self.server.lpr = Service()
        with mock.patch.dict(os.environ, {}, clear=True):
            body = orchestrator.payload(self.server)
        states = {s["key"]: s for s in body["states"]}
        self.assertEqual(states["face"]["value"], "ready")
        self.assertEqual(states["lpr"]["value"], "ready")

    def test_control_key_advertises_actions(self):
        with mock.patch.dict(os.environ, {"DIYINFERENCE_ORCHESTRATOR_CONTROL_KEY": "diyo_x"}, clear=True):
            body = orchestrator.payload(self.server)
        self.assertIn("inference.restart", body["capabilities"])
        self.assertIn("settings.get", body["capabilities"])
        self.assertIn("settings.set", body["capabilities"])
        self.assertIn("settings.restart", body["capabilities"])
        self.assertEqual("inference.reboot" in body["capabilities"],
                         orchestrator.webui.reboot_supported())

    def test_settings_snapshot_lists_detector_and_face_choices(self):
        with tempfile.TemporaryDirectory() as d:
            models = os.path.join(d, "models")
            face = os.path.join(models, "face")
            os.makedirs(face)
            detector = os.path.join(models, "yolov8n-640.rknn")
            open(detector, "wb").close()
            for name in (orchestrator.face_mod.YUNET_FILE, orchestrator.face_mod.SFACE_FILE):
                open(os.path.join(face, name), "wb").close()
            server = types.SimpleNamespace(
                state_dir=d, model=detector, face=types.SimpleNamespace(model_dir=face),
                converter=None, device="RKNN", stats=stats.Stats())
            env = {"DIY_INFERENCE_MODEL_LIBRARY": models}
            with mock.patch.dict(os.environ, env, clear=True):
                snap = orchestrator._settings_snapshot(server)
            fields = {f["key"]: f for f in snap["modules"][0]["settings"]}
            self.assertIn(detector, fields["DIY_INFERENCE_MODEL"]["choices"])
            self.assertIn(face, fields["DIY_INFERENCE_FACE_MODELS"]["choices"])
            self.assertEqual(snap["target"]["kind"], "state")

    def test_settings_set_persists_and_validates(self):
        with tempfile.TemporaryDirectory() as d:
            models = os.path.join(d, "models")
            face = os.path.join(models, "face")
            os.makedirs(face)
            detector = os.path.join(models, "yolov8n-640.rknn")
            open(detector, "wb").close()
            for name in (orchestrator.face_mod.YUNET_FILE, orchestrator.face_mod.SFACE_FILE):
                open(os.path.join(face, name), "wb").close()
            server = types.SimpleNamespace(
                state_dir=d, model=detector, face=types.SimpleNamespace(model_dir=face),
                converter=None, device="RKNN", stats=stats.Stats())
            values = json.dumps({"DIY_INFERENCE_MODEL": detector,
                                 "DIY_INFERENCE_FACE_MODELS": face,
                                 "DIY_INFERENCE_LPR_OCR_MODEL": ""})
            result, error, restart = orchestrator._settings_set(
                server, {"values": values, "restart": True})
            self.assertEqual(error, "")
            self.assertTrue(restart)
            self.assertEqual(result["changed"], ["DIY_INFERENCE_MODEL", "DIY_INFERENCE_FACE_MODELS"])
            self.assertEqual(model_selection.load(d)["DIY_INFERENCE_MODEL"], detector)
            result, error, _ = orchestrator._settings_set(
                server, {"values": json.dumps({"DIY_INFERENCE_MODEL": "/missing.rknn"})})
            self.assertIsNone(result)
            self.assertIn("existing detector file", error)
            result, error, _ = orchestrator._settings_set(
                server, {"values": json.dumps({"NOT_A_SETTING": "x"})})
            self.assertIsNone(result)
            self.assertIn("unknown setting", error)

    def test_non_detector_library_models_are_not_detector_choices(self):
        with tempfile.TemporaryDirectory() as d:
            models = os.path.join(d, "models")
            face = os.path.join(models, "face")
            other = os.path.join(models, "gfpgan")
            os.makedirs(face)
            os.makedirs(other)
            detector = os.path.join(models, "detector.rknn")
            open(detector, "wb").close()
            bad = os.path.join(other, "gfpgan_1.3.onnx")
            open(bad, "wb").close()
            with open(os.path.join(other, "model.json"), "w", encoding="utf-8") as f:
                json.dump({"kind": "gfpgan", "entry": "gfpgan_1.3.onnx"}, f)
            server = types.SimpleNamespace(
                state_dir=d, model=detector, face=types.SimpleNamespace(model_dir=face),
                converter=None, device="RKNN", stats=stats.Stats())
            with mock.patch.dict(os.environ, {"DIY_INFERENCE_MODEL_LIBRARY": models}, clear=True):
                fields = {f["key"]: f for f in orchestrator._settings_snapshot(server)["modules"][0]["settings"]}
                self.assertIn(detector, fields["DIY_INFERENCE_MODEL"]["choices"])
                self.assertNotIn(bad, fields["DIY_INFERENCE_MODEL"]["choices"])
                result, error, _ = orchestrator._settings_set(
                    server, {"values": json.dumps({"DIY_INFERENCE_MODEL": bad})})
                self.assertIsNone(result)
                self.assertIn("installed COCO detector", error)

    def test_lpr_choices_come_from_installed_caches(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as home:
            models = os.path.join(d, "models")
            os.makedirs(models)
            os.makedirs(os.path.join(home, ".cache", "fast-plate-ocr", "cct-s-v2-global-model"))
            os.makedirs(os.path.join(home, ".cache", "open-image-models",
                                    "yolo-v9-t-384-license-plate-end2end"))
            detector = os.path.join(models, "detector.rknn")
            open(detector, "wb").close()
            server = types.SimpleNamespace(
                state_dir=d, model=detector, face=types.SimpleNamespace(model_dir=models),
                converter=None, device="RKNN", stats=stats.Stats())
            env = {"HOME": home, "DIY_INFERENCE_MODEL_LIBRARY": models}
            with mock.patch.dict(os.environ, env, clear=True):
                fields = {f["key"]: f for f in orchestrator._settings_snapshot(server)["modules"][0]["settings"]}
                self.assertIn("cct-s-v2-global-model",
                              fields["DIY_INFERENCE_LPR_OCR_MODEL"]["choices"])
                self.assertIn("yolo-v9-t-384-license-plate-end2end",
                              fields["DIY_INFERENCE_LPR_DETECTOR_MODEL"]["choices"])
                result, error, _ = orchestrator._settings_set(server, {"values": json.dumps({
                    "DIY_INFERENCE_LPR_OCR_MODEL": "cct-s-v2-global-model"})})
                self.assertEqual(error, "")
                self.assertEqual(result["changed"], ["DIY_INFERENCE_LPR_OCR_MODEL"])
                result, error, _ = orchestrator._settings_set(server, {"values": json.dumps({
                    "DIY_INFERENCE_LPR_OCR_MODEL": "not-installed"})})
                self.assertIsNone(result)
                self.assertIn("installed fast-alpr", error)

    def test_model_selection_applies_at_startup(self):
        with tempfile.TemporaryDirectory() as d:
            model_selection.save(d, {"DIY_INFERENCE_MODEL": "/models/selected.rknn"})
            with mock.patch.dict(os.environ, {}, clear=True):
                model_selection.apply(d)
                self.assertEqual(os.environ["DIY_INFERENCE_MODEL"], "/models/selected.rknn")

    def test_config_requires_both_endpoint_and_key(self):
        with mock.patch.dict(os.environ, {
                "DIYINFERENCE_ORCHESTRATOR_ENDPOINT": "https://orch.example/api/v1/report",
                "DIYINFERENCE_ORCHESTRATOR_KEY": "diyo_report"}, clear=True):
            cfg = orchestrator.config()
        self.assertEqual(cfg["endpoint"], "https://orch.example/api/v1/report")
        self.assertEqual(orchestrator.commands_url(cfg),
                         "https://orch.example/api/v1/commands")

    def test_legacy_prefix_is_accepted(self):
        with mock.patch.dict(os.environ, {
                "DIY_ORCHESTRATOR_ENDPOINT": "https://orch.example/api/v1/report",
                "DIY_ORCHESTRATOR_KEY": "diyo_report"}, clear=True):
            cfg = orchestrator.config()
        self.assertEqual(cfg["key"], "diyo_report")

    def test_command_wait_config(self):
        env = {
            "DIYINFERENCE_ORCHESTRATOR_ENDPOINT": "https://orch.example/api/v1/report",
            "DIYINFERENCE_ORCHESTRATOR_KEY": "diyo_report",
            "DIYINFERENCE_ORCHESTRATOR_COMMAND_WAIT": "10s",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            cfg = orchestrator.config()
        self.assertEqual(cfg["command_wait"], 10)
        control_env = {**env, "DIYINFERENCE_ORCHESTRATOR_CONTROL_KEY": "diyo_control",
                       "DIYINFERENCE_ORCHESTRATOR_COMMAND_WAIT": "30"}
        with mock.patch.dict(os.environ, control_env, clear=True):
            bad = orchestrator.config()
        self.assertEqual(bad["command_wait"], 25)
        self.assertIn("must be from 1 to 25", bad["command_wait_error"])
        report_env = {**env, "DIYINFERENCE_ORCHESTRATOR_COMMAND_WAIT": "bogus"}
        with mock.patch.dict(os.environ, report_env, clear=True):
            report_only = orchestrator.config()
        self.assertNotIn("command_wait_error", report_only)

    def test_url_and_interval_validation(self):
        base = {
            "DIYINFERENCE_ORCHESTRATOR_ENDPOINT": "https://orch.example/api/v1/report",
            "DIYINFERENCE_ORCHESTRATOR_KEY": "diyo_report",
        }
        for endpoint in ("https://user:pass@orch.example/api/v1/report",
                         "https://orch.example/api/v1/report?x=1",
                         "https://orch.example/api/v1/report#frag",
                         "http://8.8.8.8/api/v1/report",
                         "http://134744072/api/v1/report",
                         "http://0x08080808/api/v1/report"):
            with mock.patch.dict(os.environ, {**base, "DIYINFERENCE_ORCHESTRATOR_ENDPOINT": endpoint},
                                 clear=True):
                with self.assertRaises(ValueError):
                    orchestrator.config()
        with mock.patch.dict(os.environ, {**base, "DIYINFERENCE_ORCHESTRATOR_INTERVAL": "999999999"},
                             clear=True):
            with self.assertRaises(ValueError):
                orchestrator.config()
        cfg = {"endpoint": "https://orch.example/api/v1/report", "allow_http": False}
        for explicit in ("https://orch.example/api/v1/commands?x=1",
                         "https://orch.example/api/v1/commands#frag",
                         "https://user:pass@orch.example/api/v1/commands"):
            with mock.patch.dict(os.environ, {"DIYINFERENCE_ORCHESTRATOR_COMMANDS_ENDPOINT": explicit},
                                 clear=True):
                with self.assertRaises(ValueError):
                    orchestrator.commands_url(cfg)

    def test_control_loop_uses_long_poll_without_sleeping_on_204(self):
        with tempfile.TemporaryDirectory() as d:
            agent = orchestrator.Agent(types.SimpleNamespace(state_dir=d))
            agent.cfg = {
                "endpoint": "https://o/api/v1/report", "key": "diyo_r",
                "control_key": "diyo_c", "interval": 30, "ca": "",
                "allow_http": False, "command_wait": 10,
            }

            class Stop:
                def __init__(self):
                    self.calls = 0

                def is_set(self):
                    self.calls += 1
                    return self.calls > 1

                def wait(self, seconds):
                    raise AssertionError(f"unexpected wait {seconds}")

            agent.stop = Stop()
            seen = {}

            def fake(url, cfg, **kwargs):
                seen["url"] = url
                seen["timeout"] = kwargs.get("timeout")
                return 204, b""

            with mock.patch.object(orchestrator, "_json_request", side_effect=fake):
                agent._control_loop()
        self.assertIn("wait=10s", seen["url"])
        self.assertGreaterEqual(seen["timeout"], 15)


if __name__ == "__main__":
    unittest.main()
