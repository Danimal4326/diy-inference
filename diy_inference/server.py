# SPDX-License-Identifier: AGPL-3.0-or-later
"""HTTP detector and converter service."""
import argparse
import hmac
import json
import logging
import os
import signal
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np

from .detector import Detector
from . import __version__, config

log = logging.getLogger("diy_inference")
MAX_FRAME = 64 << 20
API_VERSION = 1
SERVICE = "diy-inference"


class _Handler(BaseHTTPRequestHandler):
    server_version = "diy-inference/1"

    def log_message(self, fmt, *args):
        log.debug("%s - %s", self.client_address[0], fmt % args)

    def _json(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _authorized(self):
        token = self.server.token
        if not token:
            return True
        header = self.headers.get("Authorization", "")
        prefix = "Bearer "
        if not header.startswith(prefix):
            return False
        try:
            return hmac.compare_digest(header[len(prefix):], token)
        except TypeError:
            return False

    def do_GET(self):
        if self.path.split("?", 1)[0] not in ("/health", "/"):
            self._json(404, {"error": "not found"})
            return
        self._json(200, {"ok": True, "service": SERVICE,
                         "api": API_VERSION, "version": __version__,
                         "model": self.server.model, "device": self.server.device,
                         "converter": self.server.converter is not None})

    def do_POST(self):
        if self.path.split("?", 1)[0] != "/infer":
            self._json(404, {"error": "not found"})
            return
        if not self._authorized():
            self._json(401, {"error": "unauthorized"})
            return
        try:
            width = int(self.headers["X-Frame-Width"])
            height = int(self.headers["X-Frame-Height"])
            if self.headers.get("X-Frame-Format") != "rgb24":
                raise ValueError("only rgb24 frames are supported")
            size = width * height * 3
            if not 0 < size <= MAX_FRAME:
                raise ValueError("invalid frame size")
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError("short frame")
            image = np.frombuffer(raw, np.uint8).reshape(height, width, 3)
            bgr = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
            with self.server.model_lock:
                found = self.server.detector.detect(bgr)
            detections = [{"label": label, "score": float(score),
                           "box": [float(x), float(y), float(x + w), float(y + h)]}
                          for label, score, (x, y, w, h) in found]
            self._json(200, {"detections": detections})
        except Exception as e:  # noqa: BLE001 - one bad request must not stop the service
            log.warning("inference request failed: %s", e)
            self._json(400, {"error": str(e)})


class _Server(ThreadingHTTPServer):
    daemon_threads = True


def _protect_parent_env():
    try:
        import ctypes
        ctypes.CDLL(None, use_errno=True).prctl(4, 0, 0, 0, 0)  # PR_SET_DUMPABLE
    except Exception:  # noqa: BLE001
        pass


def _start_converter(stop):
    python = (os.environ.get("DIY_INFERENCE_CONVERT_PYTHON") or "").strip()
    run_job = (os.environ.get("DIY_INFERENCE_RUN_JOB") or
               "/opt/diy-inference/tools/model_export/run_job.py")
    if not python:
        return None
    if not os.path.exists(python) or not os.path.exists(run_job):
        log.error("converter disabled: %s or %s is missing", python, run_job)
        return None
    _protect_parent_env()
    env = os.environ.copy()
    env.pop("DIY_INFERENCE_TOKEN", None)
    env.pop("DIY_INFERENCE_TOKEN_FILE", None)
    env.setdefault("DIY_INFERENCE_CONVERT_JOBS", "/convert-jobs")
    env.setdefault("DIY_INFERENCE_MODEL_LIBRARY", "/models-lib")
    proc = subprocess.Popen([python, "-u", run_job], env=env)
    log.info("converter started with %s", python)

    def watch():
        rc = proc.wait()
        if stop.is_set():
            return
        log.error("converter exited rc=%s; restarting the inference container", rc)
        os._exit(1)

    threading.Thread(target=watch, daemon=True, name="converter").start()
    return proc


def _loopback(bind):
    return bind in ("127.0.0.1", "::1", "localhost")


def main():
    parser = argparse.ArgumentParser(prog="diy-inference")
    parser.add_argument("--model", default=os.environ.get("DIY_INFERENCE_MODEL")
                        or os.environ.get("DIYKEY_RAM_MODEL", ""))
    parser.add_argument("--bind", default=os.environ.get("DIY_INFERENCE_BIND", "127.0.0.1"))
    parser.add_argument("--port", type=int,
                        default=int(os.environ.get("DIY_INFERENCE_PORT", "8090")))
    parser.add_argument("--token", default="")
    parser.add_argument("--token-file", default="")
    args = parser.parse_args()
    if not args.model:
        parser.error("--model or DIY_INFERENCE_MODEL is required")
    try:
        token = config.token(args.token, args.token_file)
    except ValueError as e:
        parser.error(str(e))
    if token == "" and not _loopback(args.bind):
        parser.error("a non-loopback bind requires DIY_INFERENCE_TOKEN or --token-file")
    if token and not token.isascii():
        parser.error("the bearer token must be ASCII")

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    server = _Server((args.bind, args.port), _Handler)
    server.detector = Detector(args.model)
    server.model_lock = threading.Lock()
    server.model = args.model
    server.device = server.detector.session.get_providers()[0]
    server.token = token
    stop = threading.Event()
    server.converter = _start_converter(stop)

    def _stop(*_):
        stop.set()
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _stop)
    log.info("inference service on %s:%d model=%s device=%s", args.bind, args.port,
             args.model, server.device)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
        if server.converter is not None and server.converter.poll() is None:
            server.converter.terminate()
            try:
                server.converter.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.converter.kill()


if __name__ == "__main__":
    main()
