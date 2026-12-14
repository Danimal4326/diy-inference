# SPDX-License-Identifier: AGPL-3.0-or-later
"""fast-alpr plate detection and OCR for the shared inference service."""
import importlib.util
import logging
import os
import threading

import numpy as np

log = logging.getLogger("diy_inference.lpr")
PLATE_SCORE_THRESH = float(os.environ.get("DIY_INFERENCE_LPR_SCORE") or 0.5)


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

    def meta(self):
        """OCR alphabet, pad character and region names for the fusion client."""
        with self._lock:
            self._load()
            cfg = self._alpr.ocr.ocr_model.config
            return {"alphabet": list(cfg.alphabet), "pad": cfg.pad_char,
                    "regions": list(cfg.plate_regions or [])}

    def fusion_read(self, crop_bgr):
        """Raw plate detections: detector confidence, box, OCR slot and region probabilities."""
        if crop_bgr is None or crop_bgr.size == 0:
            return []
        from fast_plate_ocr.inference.plate_recognizer import (
            _load_image_from_source, preprocess_image,
        )
        with self._lock:
            self._load()
            alpr = self._alpr
            recognizer = alpr.ocr.ocr_model
            out = []
            for detection in alpr.detector.predict(crop_bgr):
                if detection.confidence < PLATE_SCORE_THRESH:
                    continue
                box = detection.bounding_box
                x1, y1 = max(box.x1, 0), max(box.y1, 0)
                x2, y2 = min(box.x2, crop_bgr.shape[1]), min(box.y2, crop_bgr.shape[0])
                plate = crop_bgr[y1:y2, x1:x2]
                if plate.size == 0:
                    continue
                if recognizer.config.image_color_mode == "rgb":
                    plate = plate[..., ::-1]
                elif recognizer.config.image_color_mode == "grayscale":
                    import cv2
                    plate = cv2.cvtColor(plate, cv2.COLOR_BGR2GRAY)
                image = preprocess_image(
                    _load_image_from_source(np.ascontiguousarray(plate), recognizer.config))
                fetch = (recognizer._fetch_outputs if recognizer.has_region_head
                         else [recognizer.plate_output_name])
                outputs = dict(zip(fetch, recognizer.model.run(fetch, {"input": image})))
                slots = np.asarray(outputs[recognizer.plate_output_name]).reshape(
                    recognizer.config.max_plate_slots, recognizer.config.vocabulary_size)
                region = (outputs.get(recognizer.region_output_name)
                          if recognizer.has_region_head else None)
                out.append({
                    "detection_confidence": float(detection.confidence),
                    "box": [float(x1), float(y1), float(x2), float(y2)],
                    "slots": slots.astype(float).tolist(),
                    "region": None if region is None else np.asarray(region).astype(float).reshape(-1).tolist(),
                })
            return out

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
