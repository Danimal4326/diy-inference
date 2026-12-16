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
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np

from .detector import Detector
from . import (__version__, config, converter as converter_mod, face as face_mod, lpr as lpr_mod,
               model_selection, orchestrator, stats as stats_mod, webui)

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

    def _read_frame(self):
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
        return cv2.cvtColor(image, cv2.COLOR_RGB2BGR)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/health":
            face = getattr(self.server, "face", None)
            lpr = getattr(self.server, "lpr", None)
            self._json(200, {"ok": True, "service": SERVICE,
                             "api": API_VERSION, "version": __version__,
                             "model": self.server.model, "device": self.server.device,
                             "converter": self.server.converter is not None,
                             "face": bool(face and face.available()),
                             "lpr": bool(lpr and lpr.available())})
            return
        if path == "/":
            if not webui._host_ok(self, self.server):
                self._json(421, {"error": "unexpected Host header"})
                return
            body = webui.index(self.server.csrf, self.server.model)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path in ("/webui.css", "/webui.js"):
            if not webui._host_ok(self, self.server):
                self._json(421, {"error": "unexpected Host header"})
                return
            body = webui._asset(path.lstrip("/"))
            ctype = "text/css; charset=utf-8" if path.endswith(".css") else "text/javascript; charset=utf-8"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/status":
            if not webui._host_ok(self, self.server):
                self._json(421, {"error": "unexpected Host header"})
                return
            self._json(200, webui.status(self.server))
            return
        if path == "/api/activity":
            if not webui._host_ok(self, self.server):
                self._json(421, {"error": "unexpected Host header"})
                return
            self._json(200, webui.activity(self.server))
            return
        if path == "/api/convert/exporters":
            if not webui._host_ok(self, self.server):
                self._json(421, {"error": "unexpected Host header"})
                return
            self._json(200, {"ok": True, "exporters": converter_mod.exporters()})
            return
        if path == "/api/convert/jobs":
            if not webui._host_ok(self, self.server):
                self._json(421, {"error": "unexpected Host header"})
                return
            try:
                jobs = converter_mod.recent(self.server.state_dir, n=10)
            except Exception as e:  # noqa: BLE001 - a broken jobs folder must not break the page
                log.warning("conversion jobs unavailable: %s", e)
                self._json(500, {"ok": False, "error": f"cannot read the jobs folder: {e}"})
                return
            self._json(200, {"ok": True, "jobs": jobs})
            return
        if path == "/lpr/meta":
            if not self._authorized():
                self._json(401, {"error": "unauthorized"})
                return
            service = getattr(self.server, "lpr", None)
            if service is None or not service.available():
                self._json(503, {"error": "lpr model is not configured"})
                return
            try:
                self._json(200, service.meta())
            except Exception as e:  # noqa: BLE001
                log.warning("LPR metadata failed: %s", e)
                self._json(503, {"error": str(e)})
            return
        if path not in ("/health", "/"):
            self._json(404, {"error": "not found"})
            return
        self._json(404, {"error": "not found"})

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path in ("/api/convert", "/api/convert/cancel"):
            error, code = webui.authorize(self, self.server)
            if error:
                self._json(code, {"ok": False, "error": error})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 8192:
                    raise ValueError("invalid body length")
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError("body must be a JSON object")
            except (ValueError, json.JSONDecodeError) as e:
                self._json(400, {"ok": False, "error": str(e)})
                return
            try:
                if path == "/api/convert":
                    job = converter_mod.create(
                        body.get("exporter"), body.get("ack") is True,
                        state_dir=self.server.state_dir, environ=os.environ)
                else:
                    job = converter_mod.cancel(
                        body.get("id"), state_dir=self.server.state_dir, environ=os.environ)
            except converter_mod.JobError as e:
                self._json(e.status, {"ok": False, "error": str(e)})
                return
            except OSError as e:
                log.warning("conversion job folder: %s", e)
                self._json(500, {"ok": False,
                                 "error": f"cannot write the jobs folder: {e}"})
                return
            self._json(200, {"ok": True, "job": job})
            return
        if path == "/api/control":
            error, code = webui.authorize(self, self.server)
            if error:
                self._json(code, {"error": error})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 8192:
                    raise ValueError("invalid body length")
                body = json.loads(self.rfile.read(length))
            except (ValueError, json.JSONDecodeError) as e:
                self._json(400, {"error": str(e)})
                return
            code, answer = webui.control(self.server, body)
            self._json(code, answer)
            return
        if path in ("/faces", "/face-embed", "/lpr", "/lpr-fusion"):
            if not self._authorized():
                self._json(401, {"error": "unauthorized"})
                return
            kind = {"/faces": "faces", "/face-embed": "face-embed",
                    "/lpr": "plates", "/lpr-fusion": "plate-fusion"}[path]
            started = time.monotonic()
            try:
                bgr = self._read_frame()
            except Exception as e:  # noqa: BLE001
                self.server.stats.record(
                    (), (time.monotonic() - started) * 1000, str(e), kind=kind)
                self._json(400, {"error": str(e)})
                return
            if path in ("/lpr", "/lpr-fusion"):
                service = getattr(self.server, "lpr", None)
                if service is None or not service.available():
                    msg = "lpr model is not configured"
                    self.server.stats.record(
                        (), (time.monotonic() - started) * 1000, msg, kind=kind)
                    self._json(503, {"error": msg})
                    return
                try:
                    plates = (service.fusion_read(bgr) if path == "/lpr-fusion"
                              else service.read(bgr))
                except Exception as e:  # noqa: BLE001
                    log.warning("LPR request failed: %s", e)
                    self.server.stats.record(
                        (), (time.monotonic() - started) * 1000, str(e), kind=kind)
                    self._json(503, {"error": str(e)})
                    return
                self.server.stats.record((), (time.monotonic() - started) * 1000, kind=kind)
                self._json(200, {"plates": plates})
                return
            service = getattr(self.server, "face", None)
            if service is None or not service.available():
                msg = "face models are not configured"
                self.server.stats.record(
                    (), (time.monotonic() - started) * 1000, msg, kind=kind)
                self._json(503, {"error": msg})
                return
            try:
                if path == "/face-embed":
                    faces = {"embedding": service.embed(bgr)}
                else:
                    faces = {"faces": service.detect(bgr)}
            except Exception as e:  # noqa: BLE001
                log.warning("face request failed: %s", e)
                self.server.stats.record(
                    (), (time.monotonic() - started) * 1000, str(e), kind=kind)
                self._json(503, {"error": str(e)})
                return
            self.server.stats.record((), (time.monotonic() - started) * 1000, kind=kind)
            self._json(200, faces)
            return
        if path != "/infer":
            self._json(404, {"error": "not found"})
            return
        if not self._authorized():
            self._json(401, {"error": "unauthorized"})
            return
        started = time.monotonic()
        try:
            bgr = self._read_frame()
            with self.server.model_lock:
                found = self.server.detector.detect(bgr)
            detections = [{"label": label, "score": float(score),
                           "box": [float(x), float(y), float(x + w), float(y + h)]}
                          for label, score, (x, y, w, h) in found]
        except Exception as e:  # noqa: BLE001 - one bad request must not stop the service
            self.server.stats.record((), (time.monotonic() - started) * 1000, str(e))
            log.warning("inference request failed: %s", e)
            self._json(400, {"error": str(e)})
            return
        self.server.stats.record(detections, (time.monotonic() - started) * 1000)
        self._json(200, {"detections": detections})


class _Server(ThreadingHTTPServer):
    daemon_threads = True


def _protect_parent_env():
    try:
        import ctypes
        ctypes.CDLL(None, use_errno=True).prctl(4, 0, 0, 0, 0)  # PR_SET_DUMPABLE
    except Exception:  # noqa: BLE001
        pass


def _start_converter(stop):
    python, run_job = webui.converter_paths()
    if not python:
        return None
    if not os.path.exists(python) or not os.path.exists(run_job):
        log.error("converter disabled: %s or %s is missing", python, run_job)
        return None
    _protect_parent_env()
    env = os.environ.copy()
    env.pop("DIY_INFERENCE_TOKEN", None)
    env.pop("DIY_INFERENCE_TOKEN_FILE", None)
    for key in ("DIYINFERENCE_ORCHESTRATOR_KEY", "DIYINFERENCE_ORCHESTRATOR_CONTROL_KEY",
                "DIY_ORCHESTRATOR_KEY", "DIY_ORCHESTRATOR_CONTROL_KEY"):
        env.pop(key, None)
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
    model_selection.apply(config.state_dir_path())
    parser = argparse.ArgumentParser(prog="diy-inference")
    parser.add_argument("--model", default=os.environ.get("DIY_INFERENCE_MODEL")
                        or os.environ.get("DIYKEY_RAM_MODEL", ""))
    parser.add_argument("--bind", default=os.environ.get("DIY_INFERENCE_BIND", "127.0.0.1"))
    parser.add_argument("--port", type=int,
                        default=int(os.environ.get("DIY_INFERENCE_PORT", "8090")))
    parser.add_argument("--token", default="")
    parser.add_argument("--token-file", default="")
    parser.add_argument("--face-models", default=os.environ.get("DIY_INFERENCE_FACE_MODELS", ""))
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
    server.face = face_mod.FaceService(args.face_models or face_mod.default_model_dir())
    server.lpr = lpr_mod.LprService()
    server.token = token
    server.bind_host = args.bind
    server.bind_port = args.port
    server.state_dir = config.state_dir_path()
    server.csrf = webui.csrf_token()
    server.stats = stats_mod.Stats()
    stop = threading.Event()
    server.converter = _start_converter(stop)
    orchestrator.Agent(server).start()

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
