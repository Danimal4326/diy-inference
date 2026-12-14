# SPDX-License-Identifier: AGPL-3.0-or-later
"""fast-alpr plate detection and OCR for the shared inference service."""
import importlib.util
import logging
import os
import threading

import numpy as np

log = logging.getLogger("diy_inference.lpr")


def _available():
    return importlib.util.find_spec("fast_alpr") is not None and \
        importlib.util.find_spec("cv2") is not None


class LprService:
    """One lazily loaded ALPR pair. Clients keep their own confidence and area policy."""

    def __init__(self):
        self._lock = threading.Lock()
        self._alpr = None
        self._error = ""

    def available(self):
        return _available()

    def status(self):
        return {"available": self.available(), "error": self._error}

    def _load(self):
        if self._alpr is not None:
            return
        if not _available():
            raise RuntimeError("fast-alpr is not installed")
        from fast_alpr import ALPR
        kwargs = {}
        detector = (os.environ.get("DIY_INFERENCE_LPR_DETECTOR_MODEL") or "").strip()
        ocr = (os.environ.get("DIY_INFERENCE_LPR_OCR_MODEL") or "").strip()
        if detector:
            kwargs["detector_model"] = detector
        if ocr:
            kwargs["ocr_model"] = ocr
        self._alpr = ALPR(detector_providers=["CPUExecutionProvider"],
                          ocr_providers=["CPUExecutionProvider"], **kwargs)

    def read(self, crop_bgr):
        """Plate reads in crop pixels: text, detector/OCR confidence and bounding box."""
        if crop_bgr is None or crop_bgr.size == 0:
            return []
        with self._lock:
            self._load()
            results = self._alpr.predict(crop_bgr)
        out = []
        for result in results:
            if not result.ocr or not result.ocr.text:
                continue
            text = result.ocr.text.replace("_", "").strip().upper()
            if not text:
                continue
            probs = result.ocr.confidence
            if isinstance(probs, (list, tuple, np.ndarray)):
                chars = [float(v) for v in list(probs)[:len(text)]]
            else:
                chars = [float(probs)] if text else []
            if not chars:
                continue
            ocr_conf = float(np.mean(chars))
            det_conf = float(result.detection.confidence)
            box = result.detection.bounding_box
            out.append({
                "text": text,
                "confidence": min(det_conf, ocr_conf),
                "detection_confidence": det_conf,
                "ocr_confidence": ocr_conf,
                "box": [float(box.x1), float(box.y1), float(box.x2), float(box.y2)],
            })
        return out
