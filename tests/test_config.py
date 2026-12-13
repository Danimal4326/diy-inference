# SPDX-License-Identifier: AGPL-3.0-or-later
"""The settings the daemon reads."""
import os
import tempfile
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

    def test_token_file(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {}, clear=True):
            path = os.path.join(d, "token")
            with open(path, "w", encoding="utf-8") as f:
                f.write("secret\n")
            self.assertEqual(config.token(path=path), "secret")

    def test_token_value_wins_over_file(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {}, clear=True):
            path = os.path.join(d, "token")
            with open(path, "w", encoding="utf-8") as f:
                f.write("file-secret\n")
            self.assertEqual(config.token("env-secret", path), "env-secret")

    def test_missing_token_file_fails(self):
        with mock.patch.dict(os.environ, {}, clear=True), self.assertRaises(ValueError):
            config.token(path="/does/not/exist")


if __name__ == "__main__":
    unittest.main()
