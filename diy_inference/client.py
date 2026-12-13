# SPDX-License-Identifier: AGPL-3.0-or-later
"""Dependency-free client for the diy-inference HTTP service."""
import json
import os
import time
from http.client import HTTPException
from urllib import error, request

SERVICE = "diy-inference"
API_VERSION = 1
DEFAULT_URLS = (
    "http://127.0.0.1:8090",
    "http://host.docker.internal:8090",
    "http://inference:8090",
    "http://diy-inference:8090",
)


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
    if value is not None:
        return value.strip()
    raw = os.environ.get("DIY_INFERENCE_TOKEN", "").strip()
    if raw:
        return raw
    path = (os.environ.get("DIY_INFERENCE_TOKEN_FILE") or "").strip()
    if not path:
        return ""
    try:
        with open(os.path.expanduser(path), encoding="utf-8") as f:
            return f.read().strip()
    except OSError as e:
        raise InferenceError(f"cannot read DIY_INFERENCE_TOKEN_FILE {path}: {e}") from e


def healthy(url=None, timeout=1.5):
    return health(url, timeout) is not None


def health(url=None, timeout=1.5):
    """Return the health object for a compatible diy-inference daemon, or None."""
    try:
        with _open(base_url(url) + "/health", timeout) as resp:
            body = json.loads(resp.read(1 << 20))
    except (OSError, ValueError, HTTPException, error.HTTPError):
        return None
    if not isinstance(body, dict) or body.get("ok") is not True:
        return None
    if body.get("service") != SERVICE:
        return None
    api = body.get("api")
    if type(api) is not int or api != API_VERSION:
        return None
    return body


def discover(urls=None, wait=0.0, timeout=0.5):
    """Return (url, health) for the first compatible daemon, or None."""
    candidates = []
    configured = (os.environ.get("DIY_INFERENCE_URL") or "").strip()
    if configured:
        candidates.append(base_url(configured))
    for url in (urls or DEFAULT_URLS):
        if url not in candidates:
            candidates.append(url)
    deadline = time.monotonic() + max(0.0, wait)
    while True:
        for url in candidates:
            found = health(url, timeout)
            if found is not None:
                return url, found
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        time.sleep(min(0.5, remaining))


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
    bearer = ""
    if token_value is not None:
        bearer = token(token_value)
    elif base_url(url) == base_url():
        bearer = token()
    if bearer:
        headers["Authorization"] = "Bearer " + bearer
    req = request.Request(base_url(url) + "/infer", data=body, headers=headers,
                          method="POST")
    try:
        with _open(req, timeout) as resp:
            answer = json.loads(resp.read())
    except error.HTTPError as e:
        raise InferenceError(e.read().decode("utf-8", "replace") or str(e)) from e
    except (OSError, ValueError, HTTPException) as e:
        raise InferenceError(str(e)) from e
    if not isinstance(answer, dict):
        raise InferenceError("unexpected inference response")
    if "error" in answer:
        raise InferenceError(answer["error"])
    return answer.get("detections") or []
