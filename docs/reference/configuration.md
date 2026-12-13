# Configuration

| Setting | Default | Meaning |
| --- | --- | --- |
| `DIY_INFERENCE_MODEL` | required | ONNX or RKNN detector path |
| `DIY_INFERENCE_DEVICE` | empty | `rknn` selects the Rockchip NPU |
| `DIY_INFERENCE_BIND` | `0.0.0.0` | Listen address |
| `DIY_INFERENCE_PORT` | `8090` | Listen port |
| `DIY_INFERENCE_TOKEN` | empty | Bearer token for `/infer` |
| `DIY_INFERENCE_STATE_DIR` | XDG state | State root |
| `DIY_INFERENCE_CONVERT_JOBS` | `<state>/convert-jobs` | Conversion job folder |
| `DIY_INFERENCE_MODEL_LIBRARY` | `<state>/models` | Installed model library |
| `DIY_INFERENCE_CONVERT_PYTHON` | empty | Converter venv Python; omit to disable conversion |

`GET /health` returns the model, the loaded provider and whether the converter child is running. `POST /infer` accepts a raw `rgb24` frame with `X-Frame-Width`, `X-Frame-Height` and `X-Frame-Format: rgb24`, and returns `{ "detections": [{ "label", "score", "box": [x1,y1,x2,y2] }] }`.
