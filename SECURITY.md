<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
# Security policy

This service loads models and may expose an inference endpoint. Run it on hardware and networks you control.

## Reporting a vulnerability

Report it privately through the repository's **Security** tab. Include the affected version or commit, the smallest reproduction, and whether the model backend is ONNX, OpenVINO or RKNN. Do not include secrets, model licenses, camera footage or event text.

## What to keep in mind

The HTTP endpoint can use the loaded model and, when configured, the converter. Bind it to a trusted network. Set `DIY_INFERENCE_TOKEN` for any endpoint reachable beyond loopback. Keep models, conversion jobs and state outside the repository and mode 600 where they contain credentials or personal data.
