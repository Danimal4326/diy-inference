# SPDX-License-Identifier: AGPL-3.0-or-later
"""YuNet face detection and SFace embeddings for the shared inference service."""
import logging
import os
import threading

import cv2
import numpy as np

from . import config

log = logging.getLogger("diy_inference.face")

YUNET_FILE = "face_detection_yunet_2023mar.onnx"
SFACE_FILE = "face_recognition_sface_2021dec.onnx"


class FaceService:
    """The face model is shared by key and port; clients keep their own policy."""

    def __init__(self, model_dir, score=0.8):
        self.model_dir = os.path.expanduser(model_dir or "")
        self.score = float(score)
        self._lock = threading.Lock()
        self._yunet = None
        self._sface = None
        self._error = ""

    def available(self):
        if not hasattr(cv2, "FaceDetectorYN") or not hasattr(cv2, "FaceRecognizerSF"):
            return False
        return all(os.path.isfile(os.path.join(self.model_dir, name))
                   for name in (YUNET_FILE, SFACE_FILE))

    def status(self):
        return {"available": self.available(), "model_dir": self.model_dir,
                "error": self._error}

    def _load(self):
        if self._yunet is not None and self._sface is not None:
            return
        if not self.available():
            raise RuntimeError("face models are not installed")
        self._yunet = cv2.FaceDetectorYN.create(
            os.path.join(self.model_dir, YUNET_FILE), "", (320, 320), self.score)
        self._sface = cv2.FaceRecognizerSF.create(
            os.path.join(self.model_dir, SFACE_FILE), "")

    def detect(self, image_bgr):
        """Faces in a BGR image: box, score, landmarks, embedding and crop sharpness."""
        if image_bgr is None or image_bgr.size == 0:
            return []
        with self._lock:
            self._load()
            height, width = image_bgr.shape[:2]
            self._yunet.setInputSize((width, height))
            _, found = self._yunet.detect(image_bgr)
            if found is None:
                return []
            out = []
            for row in found:
                aligned = self._sface.alignCrop(image_bgr, row)
                embedding = self._sface.feature(aligned).reshape(-1).astype(float).tolist()
                out.append({
                    "box": [float(row[0]), float(row[1]), float(row[2]), float(row[3])],
                    "score": float(row[14]),
                    "landmarks": [float(v) for v in row[4:14]],
                    "embedding": embedding,
                    "sharpness": float(cv2.Laplacian(aligned, cv2.CV_64F).var()),
                })
            return out

    def embed(self, crop_bgr):
        """SFace embedding for a face crop without running YuNet."""
        if crop_bgr is None or crop_bgr.size == 0:
            return []
        with self._lock:
            self._load()
            return self._sface.feature(cv2.resize(crop_bgr, (112, 112))) \
                .reshape(-1).astype(float).tolist()


def default_model_dir():
    explicit = (os.environ.get("DIY_INFERENCE_FACE_MODELS") or "").strip()
    if explicit:
        return os.path.expanduser(explicit)
    library = (os.environ.get("DIY_INFERENCE_MODEL_LIBRARY") or "").strip()
    if not library:
        library = os.path.join(config.state_dir_path(), "models")
    return os.path.join(os.path.expanduser(library), "face")
