# SPDX-License-Identifier: AGPL-3.0-or-later
"""The settings the daemon reads."""
import os
import unittest
from unittest import mock

from diy_inference import config


class ConfigTest(unittest.TestCase):
    def test_explicit_state_dir(self):
        with mock.patch.dict(os.environ, {"DIY_INFERENCE_STATE_DIR": "/tmp/inference"}):
            self.assertEqual(config.state_dir_path(), "/tmp/inference")

    def test_model_env(self):
        with mock.patch.dict(os.environ, {"DIY_INFERENCE_MODEL": "/models/detector.onnx"}):
            self.assertEqual(config.model_path("DIY_INFERENCE_RAM_MODEL"), "/models/detector.onnx")


if __name__ == "__main__":
    unittest.main()
