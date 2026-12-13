# SPDX-License-Identifier: AGPL-3.0-or-later
"""One COCO detector, local ONNX or Rockchip RKNN."""
import ast
import logging
import os
import threading

import cv2
import numpy as np

from . import ov_session, rknn_model

log = logging.getLogger("diy_inference.detector")


class _RknnYoloSession:
    """The part of an onnxruntime session this detector uses, on the Rockchip NPU."""

    def __init__(self, path):
        import types
        self.path = path
        self.model = rknn_model.RknnModel(path)
        side = rknn_model.read_sidecar(path)
        self.size = int(side.get("input_size") or 0)
        self.names = side.get("names")
        if not self.size or not isinstance(self.names, dict):
            raise RuntimeError(f"RKNN detector {path} needs {rknn_model.sidecar(path)} "
                               "with input_size and names")
        self.input_name = "images"
        self._types = types

    def get_inputs(self):
        return [self._types.SimpleNamespace(
            name=self.input_name, shape=[1, 3, self.size, self.size])]

    def get_outputs(self):
        return [self._types.SimpleNamespace(name="output", shape=[1, 84, None])]

    def get_modelmeta(self):
        return self._types.SimpleNamespace(
            custom_metadata_map={"names": repr(self.names)})

    def get_providers(self):
        return ["RKNN"]

    def run(self, names, feed):
        x = np.rint(feed[self.input_name] * 255).astype(np.uint8).transpose(0, 2, 3, 1)
        boxes, scores = self.model.infer([np.ascontiguousarray(x)])[:2]
        return [np.concatenate([boxes.reshape(1, 4, -1),
                                scores.reshape(1, len(self.names), -1)], axis=1)]


class Detector:
    def __init__(self, model_path, conf=0.35, iou=0.5):
        self.conf, self.iou = conf, iou
        device = (os.environ.get("DIY_INFERENCE_DEVICE")
                  or os.environ.get("DIYKEY_RAM_DEVICE") or "").strip().lower()
        rknn_path = (rknn_model.model_for(model_path)
                     if device in ("npu", "rknn", "rockchip")
                     or model_path.lower().endswith(".rknn") else None)
        session = None
        if rknn_path and os.path.exists(rknn_path) and rknn_model.available():
            try:
                session = _RknnYoloSession(rknn_path)
            except Exception as e:  # noqa: BLE001
                log.warning("RKNN model %s unusable (%r); using ONNX", rknn_path, e)
        if session is None:
            if model_path.lower().endswith(".rknn"):
                raise RuntimeError(f"RKNN detector {model_path} is not usable")
            session = ov_session.session(model_path, ["CPUExecutionProvider"])
        inp = session.get_inputs()[0]
        self.session = session
        self.input_name = inp.name
        self.size = int(inp.shape[2])
        raw_names = session.get_modelmeta().custom_metadata_map.get("names")
        try:
            labels = ast.literal_eval(raw_names) if isinstance(raw_names, str) else raw_names
        except (ValueError, SyntaxError):
            labels = {}
        self.labels = {}
        if isinstance(labels, dict):
            for key, value in labels.items():
                try:
                    self.labels[int(key)] = value
                except (TypeError, ValueError):
                    pass
        log.info("detector %s (%dpx, %d classes)", model_path, self.size, len(self.labels))

    def _letterbox(self, img):
        h, w = img.shape[:2]
        scale = self.size / max(h, w)
        nh, nw = round(h * scale), round(w * scale)
        canvas = np.full((self.size, self.size, 3), 114, np.uint8)
        top, left = (self.size - nh) // 2, (self.size - nw) // 2
        canvas[top:top + nh, left:left + nw] = cv2.resize(img, (nw, nh))
        return canvas, scale, left, top

    def detect(self, img_bgr):
        """[(label, score, (x, y, w, h) in image pixels)] after NMS."""
        canvas, scale, left, top = self._letterbox(img_bgr)
        x = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB).transpose(2, 0, 1)[None]
        x = x.astype(np.float32) / 255
        out = self.session.run(None, {self.input_name: x})[0][0].T
        scores = out[:, 4:]
        cls = scores.argmax(1)
        best = scores[np.arange(len(cls)), cls]
        keep = best >= self.conf
        boxes, best, cls = out[keep, :4], best[keep], cls[keep]
        rects = [[float((cx - bw / 2 - left) / scale),
                  float((cy - bh / 2 - top) / scale),
                  float(bw / scale), float(bh / scale)]
                 for cx, cy, bw, bh in boxes]
        idx = cv2.dnn.NMSBoxes(rects, best.tolist(), self.conf, self.iou) if rects else []
        return [(self.labels.get(int(cls[i]), str(int(cls[i]))), float(best[i]),
                 tuple(rects[i])) for i in np.array(idx).flatten()]
