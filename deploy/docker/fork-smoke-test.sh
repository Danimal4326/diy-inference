#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# Fork-only: check a built Dockerfile.openvino image has its parts, then start the service.
# Usage: deploy/docker/fork-smoke-test.sh <image> [docker|podman]
set -eu
image=$1
engine=${2:-docker}

$engine run --rm --network none "$image" python -c '
import cv2, openvino, diy_inference
from fast_alpr import ALPR
print("openvino", openvino.__version__, openvino.Core().available_devices)
d = "/opt/diy-inference/models/face/"
cv2.FaceDetectorYN.create(d + "face_detection_yunet_2023mar.onnx", "", (320, 320))
cv2.FaceRecognizerSF.create(d + "face_recognition_sface_2021dec.onnx", "")
print("face models ok")
ALPR(detector_providers=["CPUExecutionProvider"], ocr_providers=["CPUExecutionProvider"])
print("plate models ok (offline)")
'
$engine run --rm --network none --entrypoint /export-venv/bin/python "$image" \
    -c 'import torch, onnx; print("converter venv ok, torch", torch.__version__)'

# The service itself. It needs a detector model, so the converter venv writes a stand-in with
# the YOLO output layout (4 box rows + one score row per class, `names` in the metadata) that
# always reports one person; /infer must return it.
tmp=$(mktemp -d)
chmod 777 "$tmp"
$engine run --rm --network none -v "$tmp:/m" --entrypoint /export-venv/bin/python "$image" -c '
import numpy as np, onnx
from onnx import helper, TensorProto, numpy_helper
out = np.zeros((1, 6, 1), np.float32)
out[0, :4, 0] = [32, 32, 16, 16]  # cx, cy, w, h in model pixels
out[0, 4, 0] = 0.9                 # person
g = helper.make_graph(
    [helper.make_node("Constant", [], ["output0"], value=numpy_helper.from_array(out))],
    "smoke", [helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, 64, 64])],
    [helper.make_tensor_value_info("output0", TensorProto.FLOAT, [1, 6, 1])])
m = helper.make_model(g, opset_imports=[helper.make_opsetid("", 17)])
m.ir_version = 8
onnx.helper.set_model_props(m, {"names": repr({0: "person", 1: "car"})})
onnx.save(m, "/m/smoke.onnx")
print("stand-in model written")
'
name=diy-inference-smoke-$$
$engine run -d --name "$name" -v "$tmp:/m:ro" -e DIY_INFERENCE_MODEL=/m/smoke.onnx \
    -e DIY_INFERENCE_OPENVINO_DEVICE=CPU "$image" >/dev/null
trap '$engine rm -f "$name" >/dev/null 2>&1 || true; rm -rf "$tmp" 2>/dev/null || true' EXIT
ok=""
for _ in $(seq 1 60); do
    if out=$($engine exec "$name" python -c 'import urllib.request as u; print(u.urlopen("http://127.0.0.1:8090/health", timeout=2).read().decode())' 2>/dev/null); then
        ok=1; break
    fi
    sleep 1
done
if [ -z "$ok" ]; then
    $engine logs "$name" 2>&1 | tail -n 30
    echo "smoke test failed: /health never answered" >&2
    exit 1
fi
echo "$out"
echo "$out" | python3 -c 'import json, sys; h = json.load(sys.stdin); assert h["ok"] and h["face"] and h["lpr"] and h["device"].startswith("OpenVINO"), h'
$engine exec "$name" python -c '
import numpy as np
from diy_inference import client
r = client.detect(np.zeros((64, 64, 3), np.uint8), url="http://127.0.0.1:8090")
print("infer:", r)
assert r and r[0]["label"] == "person", r
'
$engine logs "$name" 2>&1 | grep -E "OpenVINO|detector" | head -n 3
echo "smoke test passed: $image"
