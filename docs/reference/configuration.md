# Configuration

| Setting | Default | Meaning |
| --- | --- | --- |
| `DIY_INFERENCE_MODEL` | required | ONNX or RKNN detector path |
| `DIY_INFERENCE_DEVICE` | empty | `rknn` selects the Rockchip NPU |
| `DIY_INFERENCE_FACE_MODELS` | `<model library>/face` | Face model directory |
| `DIY_INFERENCE_LPR_DETECTOR_MODEL` | fast-alpr default | Plate detector model name |
| `DIY_INFERENCE_LPR_OCR_MODEL` | fast-alpr default | Plate OCR model name |
| `DIY_INFERENCE_ACCEL` | empty | `openvino` selects the OpenVINO session wrapper |
| `DIY_INFERENCE_THREADS` | up to 8, or CPU count | Re-ID Torch worker thread cap |
| `DIY_INFERENCE_BIND` | `127.0.0.1` | Listen address; non-loopback requires a token |
| `DIY_INFERENCE_PORT` | `8090` | Listen port |
| `DIY_INFERENCE_ADVERTISE_URL` | derived from bind and port | Base URL advertised to the orchestrator for host selection |
| `DIY_INFERENCE_TOKEN` | empty | Bearer token for `/infer` |
| `DIY_INFERENCE_TOKEN_FILE` | empty | Read the token from this file when no value is set |
| `DIY_INFERENCE_STATE_DIR` | XDG state | State root |
| `DIY_INFERENCE_CONVERT_JOBS` | `<state>/convert-jobs` | Conversion job folder |
| `DIY_INFERENCE_MODEL_LIBRARY` | `<state>/models` | Installed model library |
| `DIY_INFERENCE_CONVERT_PYTHON` | empty | Converter venv Python; omit to disable conversion |
| `DIY_INFERENCE_RUN_JOB` | installed `tools/model_export/run_job.py` | Conversion runner path |
| `DIY_INFERENCE_UI_HOSTS` | empty | Extra hostnames allowed by the console Host check |

`GET /health` is unauthenticated and returns `ok`, `service`, `api`, `version`,
the model, the loaded provider and whether the converter child is running.
`POST /infer` accepts a raw `rgb24` frame with `X-Frame-Width`,
`X-Frame-Height` and `X-Frame-Format: rgb24`, and returns
`{ "detections": [{ "label", "score", "box": [x1,y1,x2,y2] }] }`.

`POST /faces` accepts the same frame headers and returns faces with `box`,
`score`, `landmarks`, `sharpness` and a 128-float `embedding`.
`POST /face-embed` returns only `{ "embedding": [...] }` for a face crop.
`POST /lpr` returns `{ "plates": [{ "text", "confidence", "box" }] }`.
All three require the same bearer token as `/infer` and return 503 when their
optional model is not installed.

See the [install contract](install-contract.md) for the service paths, client
modes and uninstall rules.
