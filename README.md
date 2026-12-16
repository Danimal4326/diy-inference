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
diy-inference --model /path/to/yolov9-s-320.onnx --bind 127.0.0.1
```

The service listens on `127.0.0.1:8090` and exposes `GET /health`, `POST /infer`, `POST /faces`, `POST /face-embed` and `POST /lpr`. A non-loopback bind requires a token; the installer generates one for that case. A manual start can set `DIY_INFERENCE_TOKEN` or `DIY_INFERENCE_TOKEN_FILE`.

## At a glance

| | |
| --- | --- |
| **What** | A shared detector and model-conversion daemon |
| **Clients** | diy-key, diy-port, or any local HTTP client |
| **Backends** | ONNX Runtime on CPU, OpenVINO when available, RKNN on Rockchip |
| **Deployment** | systemd on Linux, launchd on macOS, a separate Compose project in Docker |

## How it works

The daemon owns one detector and one converter. Clients send RGB frames to `/infer` and receive COCO labels and boxes. When face models are installed it also serves YuNet/SFace detection and embeddings on `/faces` and `/face-embed`; when `fast-alpr` is installed it serves plate reads on `/lpr`. It can also run conversion jobs from a shared jobs folder and install the result into a model library.

The process is independent of the device projects. Key and port only need the URL or the `diy-inference` network, so removing either client leaves the service running. The paths, API version, client modes and uninstall rules are in [docs/reference/install-contract.md](docs/reference/install-contract.md).

The daemon also serves a local console at `http://127.0.0.1:8090/` and can report to a diy-orchestrator as its own project. The console shows request counts, latency, labels, host load, Face/LPR availability, converter state and jobs, with restart and reboot controls. It does not select models; the client projects and the model library do that.

## Features

- One loaded detector, shared by local clients.
- HTTP health and inference endpoints.
- ONNX, OpenVINO and Rockchip RKNN detector backends.
- A model converter child for the model-export jobs.
- A local console with request, error, latency, label and host statistics.
- Restart and host-reboot controls, also exposed through the orchestrator.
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
sudo deploy/linux/install.sh --model /path/to/yolov9-s-320.onnx \
  --face-models /path/to/face-models
```

macOS:

```sh
deploy/macos/install.sh --model /path/to/yolov9-s-320.onnx \
  --face-models /path/to/face-models
```

Docker:

```sh
deploy/docker/install.sh --model /path/to/yolov9-s-320.onnx \
  --face-models /path/to/face-models
```

The face model directory contains `face_detection_yunet_2023mar.onnx` and
`face_recognition_sface_2021dec.onnx`. Omit `--face-models` if face endpoints
are not needed. LPR requires the optional `fast-alpr` package, which the
project installs; the plate models are fetched by that package on first use.

The installers create a token for a non-loopback bind, keep state under the host state directory and default to `127.0.0.1:8090`. They copy the detector model into that state directory. Re-running one updates the code, preserves the device setting and restarts the service. A client uninstall does not remove the service; use `deploy/*/uninstall.sh` explicitly. Docker publishes loopback by default and mounts one host state directory.

Clients use `http://127.0.0.1:8090` by default. A remote client sets the URL and, if configured, the token.

Open the local console at `http://127.0.0.1:8090/`; the guide is
[docs/how-to/webui.md](docs/how-to/webui.md). Reporting to an orchestrator is in
[docs/how-to/orchestrator.md](docs/how-to/orchestrator.md).

## Configuration

| Setting | Default | Meaning |
| --- | --- | --- |
| `DIY_INFERENCE_MODEL` | required | Detector model path |
| `DIY_INFERENCE_DEVICE` | empty | `rknn` for the Rockchip NPU |
| `DIY_INFERENCE_BIND` | `127.0.0.1` | Listen address; non-loopback needs a token |
| `DIY_INFERENCE_PORT` | `8090` | Listen port |
| `DIY_INFERENCE_ADVERTISE_URL` | derived from bind and port | Base URL advertised to the orchestrator for host selection |
| `DIY_INFERENCE_TOKEN` | empty | Bearer token for remote clients |
| `DIY_INFERENCE_TOKEN_FILE` | empty | Read the token from this file when no value is set |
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

The HTTP endpoint can access a loaded model and, when configured, the converter. It binds to loopback by default. A non-loopback bind requires a token; keep the token file mode 0600 and keep model and job directories outside the repository. A remote client over plain HTTP exposes its bearer token to the network; terminate TLS in front of the service or keep it on a trusted network.

## License

AGPL-3.0-or-later. See [LICENSE](LICENSE).
