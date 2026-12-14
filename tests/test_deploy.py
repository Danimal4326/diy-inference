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
                     "convert-jobs", "token", "/state", "127.0.0.1"):
            self.assertIn(word, text)

    def test_installers_require_a_model_and_create_a_token(self):
        for path in ("deploy/linux/install.sh", "deploy/macos/install.sh",
                     "deploy/docker/install.sh"):
            text = read(path)
            self.assertIn("--model", text)
            self.assertIn("--face-models", text)
            self.assertIn("token", text)

    def test_docker_installer_keeps_state_outside_the_checkout(self):
        text = read("deploy/docker/install.sh")
        self.assertIn("/var/lib/diy-inference", text)
        self.assertIn("--env-file", text)
        self.assertNotIn("HERE/state", text)

    def test_linux_installer_installs_the_converter_environment(self):
        text = read("deploy/linux/install.sh")
        self.assertIn("export-venv", text)
        self.assertIn("requirements.txt", text)
        self.assertIn("TOKEN_FILE=$CONF/token", text)
        self.assertIn("DIY_INFERENCE_TOKEN_FILE=%s", text)

    def test_docker_project_does_not_collide_with_the_key_stack(self):
        text = read("deploy/docker/compose.yaml")
        self.assertIn("name: diy-inference-service", text)
        self.assertIn("image: diy-inference-service:local", text)
        self.assertIn("name: diy-inference", text)

    def test_systemd_unit_runs_the_package(self):
        text = read("deploy/linux/diy-inference.service")
        self.assertIn("python -m diy_inference", text)
        self.assertIn("EnvironmentFile=-__CONF__/env", text)
        install = read("deploy/linux/install.sh")
        self.assertIn("s|__DIR__|$DIR|g", install)
        self.assertIn("s|__CONF__|$CONF|g", install)


if __name__ == "__main__":
    unittest.main()
