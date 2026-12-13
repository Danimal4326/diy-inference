# SPDX-License-Identifier: AGPL-3.0-or-later
"""Compose and unit files keep the shared paths and service names."""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(path):
    with open(os.path.join(ROOT, path)) as f:
        return f.read()


class DeploymentTest(unittest.TestCase):
    def test_compose_has_the_shared_service_contract(self):
        text = read("deploy/docker/compose.yaml")
        for word in ("inference:", "diy-inference", "DIY_INFERENCE_MODEL",
                     "convert-jobs", "models-lib", "8090"):
            self.assertIn(word, text)

    def test_systemd_unit_runs_the_package(self):
        text = read("deploy/linux/diy-inference.service")
        self.assertIn("python -m diy_inference", text)
        self.assertIn("EnvironmentFile=-/etc/diy-inference/env", text)


if __name__ == "__main__":
    unittest.main()
