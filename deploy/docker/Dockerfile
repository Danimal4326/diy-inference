# SPDX-License-Identifier: AGPL-3.0-or-later
FROM python:3.11-slim-bookworm

RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
       ca-certificates curl ffmpeg git libgl1 libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/diy-inference
COPY pyproject.toml README.md ./
COPY diy_inference/ diy_inference/
COPY tools/ tools/
RUN pip install --no-cache-dir .
RUN python -m venv /export-venv \
    && /export-venv/bin/pip install --no-cache-dir -r tools/model_export/requirements.txt

ENV DIY_INFERENCE_MODEL=/models/yolov9-s-320.onnx \
    DIY_INFERENCE_CONVERT_JOBS=/convert-jobs \
    DIY_INFERENCE_MODEL_LIBRARY=/models-lib \
    DIY_INFERENCE_CONVERT_PYTHON=/export-venv/bin/python \
    PYTHONUNBUFFERED=1

VOLUME ["/models", "/models-lib", "/convert-jobs"]
EXPOSE 8090
CMD ["python", "-m", "diy_inference"]
