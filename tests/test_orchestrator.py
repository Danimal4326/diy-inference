# SPDX-License-Identifier: AGPL-3.0-or-later
"""Report shape and environment prefixes for the orchestrator agent."""
import os
import types
import unittest
from unittest import mock

from diy_inference import orchestrator, stats


class PayloadTest(unittest.TestCase):
    def setUp(self):
        self.server = types.SimpleNamespace(
            model="/models/yolov9-s-320.onnx",
            device="CPUExecutionProvider",
            converter=None,
            state_dir="/tmp",
            stats=stats.Stats(),
        )

    def test_payload_shape(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            body = orchestrator.payload(self.server)
        self.assertEqual(body["schema"], "diy.info/v1")
        self.assertEqual(body["kind"], "diy-inference")
        self.assertEqual(body["instance"]["health"], "ok")
        self.assertIn("inference.requests", {m["key"] for m in body["metrics"]})
        self.assertEqual(body["capabilities"], [])

    def test_control_key_advertises_actions(self):
        with mock.patch.dict(os.environ, {"DIYINFERENCE_ORCHESTRATOR_CONTROL_KEY": "diyo_x"}, clear=True):
            body = orchestrator.payload(self.server)
        self.assertIn("inference.restart", body["capabilities"])
        self.assertEqual("inference.reboot" in body["capabilities"],
                         orchestrator.webui.reboot_supported())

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


if __name__ == "__main__":
    unittest.main()
