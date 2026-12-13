# diy-inference: one detector for every DIY device service

> [!WARNING]
> This service loads models and, on a Rockchip host, uses the NPU. Run it on a host you control, with models you have the right to use.

> [!NOTE]
> This is an AI-assisted interoperability project. No vendor firmware or binaries are included. See [Legal](#legal).

## Quick start

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
diy-inference --model /path/to/yolov9-s-320.onnx
```

The service listens on `0.0.0.0:8090` and exposes `GET /health` and `POST /infer`. Set `DIY_INFERENCE_TOKEN` to require a bearer token.

## At a glance

| | |
| --- | --- |
| **What** | A shared detector and model-conversion daemon |
| **Clients** | diy-key, diy-port, or any local HTTP client |
| **Backends** | ONNX Runtime on CPU, OpenVINO when available, RKNN on Rockchip |
| **Deployment** | systemd on Linux, launchd on macOS, a separate Compose project in Docker |

## How it works

The daemon owns one detector and one converter. Clients send RGB frames to `/infer` and receive COCO labels and boxes. It can also run conversion jobs from a shared jobs folder and install the result into a model library.

The process is independent of the device projects. Key and port only need the URL or the `diy-inference` network, so removing either client leaves the service running.

## Features

- One loaded detector, shared by local clients.
- HTTP health and inference endpoints.
- ONNX, OpenVINO and Rockchip RKNN detector backends.
- A model converter child for the model-export jobs.
- Local systemd/launchd and Docker deployment.
- Optional bearer-token authentication for remote clients.

## Requirements

- Python 3.11 or newer.
- A model file in ONNX or RKNN format.
- `git` and the export dependencies for conversion jobs.
- A Rockchip runtime and `librknnrt` for the RKNPU backend.

## Repository layout

```text
diy_inference/
  detector.py       one ONNX/RKNN detector
  server.py         HTTP API and converter supervisor
  converter.py      conversion job protocol
  client.py         dependency-free client
  config.py         paths and settings
  targets/          platform adapters
deploy/docker/      separate Compose stack
deploy/linux/       systemd unit and installer
deploy/macos/       launchd unit and installer
tools/model_export/ model exporters and conversion job runner
docs/               published documentation
tests/              unit tests
```

## Install / Usage

Linux:

```sh
sudo deploy/linux/install.sh
```

macOS:

```sh
deploy/macos/install.sh
```

Docker:

```sh
docker compose -f deploy/docker/compose.yaml up -d --build
```

Clients use `http://127.0.0.1:8090` by default. A remote client sets the URL and, if configured, the token.

## Configuration

| Setting | Default | Meaning |
| --- | --- | --- |
| `DIY_INFERENCE_MODEL` | required | Detector model path |
| `DIY_INFERENCE_DEVICE` | empty | `rknn` for the Rockchip NPU |
| `DIY_INFERENCE_BIND` | `0.0.0.0` | Listen address |
| `DIY_INFERENCE_PORT` | `8090` | Listen port |
| `DIY_INFERENCE_TOKEN` | empty | Bearer token for remote clients |
| `DIY_INFERENCE_STATE_DIR` | XDG state | State, jobs and model library root |
| `DIY_INFERENCE_CONVERT_JOBS` | `<state>/convert-jobs` | Conversion jobs |
| `DIY_INFERENCE_MODEL_LIBRARY` | `<state>/models` | Installed models |

## Verification

```sh
python -m unittest discover -s tests -v
```

The tests cover the HTTP API, client authentication, configuration and deployment files. A model and hardware are needed for a real inference check.

<a name="legal"></a>

<details>
<summary><b>Legal</b></summary>

Not affiliated with or endorsed by Ubiquiti Inc. UniFi and Protect are trademarks of Ubiquiti Inc. No vendor firmware or binaries are included.

</details>

<details>
<summary><b>Disclaimer</b></summary>

This is a proof of concept, provided as is, without warranty of any kind. The authors are not liable for any loss or damage arising from its use.

</details>

## Security

The HTTP endpoint can access a loaded model and, when configured, the converter. Bind it to a trusted network, set `DIY_INFERENCE_TOKEN` for remote clients, and keep model and job directories outside the repository.

## License

AGPL-3.0-or-later. See [LICENSE](LICENSE).
