# SPDX-License-Identifier: AGPL-3.0-or-later
"""Dependency-free client for the diy-inference HTTP service."""
import json
import os
from urllib import error, request


class InferenceError(RuntimeError):
    pass


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _open(req, timeout):
    return request.build_opener(_NoRedirect).open(req, timeout=timeout)


def base_url(value=None):
    raw = (value or os.environ.get("DIY_INFERENCE_URL")
           or "http://127.0.0.1:8090").strip()
    return raw.rstrip("/")


def token(value=None):
    raw = value if value is not None else os.environ.get("DIY_INFERENCE_TOKEN", "")
    return raw.strip()


def healthy(url=None, timeout=1.5):
    try:
        with _open(base_url(url) + "/health", timeout) as resp:
            body = json.loads(resp.read())
    except (OSError, ValueError, error.HTTPError):
        return False
    return isinstance(body, dict) and bool(body.get("ok"))


def detect(image_rgb, width=None, height=None, *, url=None, token_value=None,
           timeout=30.0):
    """Return the daemon's detections for an RGB byte buffer or an array-like image."""
    if width is None or height is None:
        shape = getattr(image_rgb, "shape", None)
        if not shape or len(shape) < 2:
            raise InferenceError("width and height are required for a byte buffer")
        height, width = int(shape[0]), int(shape[1])
    try:
        body = bytes(image_rgb)
    except TypeError as e:
        raise InferenceError("image must be bytes or a contiguous array") from e
    if len(body) != width * height * 3:
        raise InferenceError("image size does not match width x height x 3")
    headers = {
        "Content-Type": "application/octet-stream",
        "X-Frame-Width": str(width),
        "X-Frame-Height": str(height),
        "X-Frame-Format": "rgb24",
    }
    bearer = token(token_value)
    if bearer:
        headers["Authorization"] = "Bearer " + bearer
    req = request.Request(base_url(url) + "/infer", data=body, headers=headers,
                          method="POST")
    try:
        with _open(req, timeout) as resp:
            answer = json.loads(resp.read())
    except error.HTTPError as e:
        raise InferenceError(e.read().decode("utf-8", "replace") or str(e)) from e
    except (OSError, ValueError) as e:
        raise InferenceError(str(e)) from e
    if not isinstance(answer, dict):
        raise InferenceError("unexpected inference response")
    if "error" in answer:
        raise InferenceError(answer["error"])
    return answer.get("detections") or []
