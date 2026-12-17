# SPDX-License-Identifier: AGPL-3.0-or-later
"""Report diy-inference to a diy-orchestrator and execute its control actions."""
import email.utils
import json
import logging
import os
import random
import re
import socket
import subprocess
import threading
import ipaddress
from datetime import datetime, timezone
from urllib import error, parse, request

from . import __version__, face as face_mod, model_selection, stats, webui

log = logging.getLogger("diy_inference.orchestrator")

SCHEMA = "diy.info/v1"
KIND = "diy-inference"
PREFIX = "DIYINFERENCE_ORCHESTRATOR_"
LEGACY = "DIY_ORCHESTRATOR_"
CAPABILITIES = ("inference.restart", "inference.reboot", "settings.get",
                "settings.set", "settings.restart")
POLL_S = 5.0
TIMEOUT = 10.0
DEFAULT_COMMAND_WAIT = 25
MAX_COMMAND_WAIT = 25
MAX_INTERVAL = 86400
_HOME_SUFFIXES = (".local", ".lan", ".home.arpa", ".internal")
MAX_RETRY_AFTER = 900


def _home_host(host):
    host = (host or "").strip().lower()
    if not host:
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        try:
            ip = ipaddress.IPv4Address(socket.inet_aton(host))
        except (OSError, ValueError):
            ip = None
    if ip is not None:
        if ip.is_private or ip.is_loopback:
            return True
        raw = ip.packed
        return ip.version == 4 and raw[0] == 100 and 64 <= raw[1] <= 127
    return "." not in host or host.endswith(_HOME_SUFFIXES)


def _validate_url(raw, allow_http, label):
    text = str(raw or "").strip()
    parts = parse.urlsplit(text)
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise ValueError(f"{label} must use http or https")
    if "@" in parts.netloc:
        raise ValueError(f"{label} must not carry a user name or password")
    if parts.query or parts.fragment:
        raise ValueError(f"{label} must not carry a query or fragment")
    if parts.scheme.lower() == "http" and not allow_http and not _home_host(parts.hostname):
        raise ValueError(f"use https for {label}, or set ALLOW_HTTP=1")
    return text


def _warned():
    return getattr(_warned, "done", False)


def _env(name):
    value = os.environ.get(PREFIX + name)
    if value is not None:
        return value
    value = os.environ.get(LEGACY + name)
    if value is not None and not _warned():
        log.warning("DIY_ORCHESTRATOR_* is deprecated; use DIYINFERENCE_ORCHESTRATOR_*")
        _warned.done = True
    return value


def _command_wait_seconds(raw=None):
    if raw is None or str(raw).strip() == "":
        if raw is None:
            raw = _env("COMMAND_WAIT")
    if raw is None or str(raw).strip() == "":
        return DEFAULT_COMMAND_WAIT
    text = str(raw).strip()
    if text.endswith("s"):
        text = text[:-1]
    try:
        seconds = int(text)
    except (TypeError, ValueError) as e:
        raise ValueError("DIYINFERENCE_ORCHESTRATOR_COMMAND_WAIT must be an integer from 1 to 25 seconds") from e
    if seconds < 1 or seconds > MAX_COMMAND_WAIT:
        raise ValueError(f"DIYINFERENCE_ORCHESTRATOR_COMMAND_WAIT must be from 1 to {MAX_COMMAND_WAIT} seconds")
    return seconds


def config():
    endpoint = (_env("ENDPOINT") or "").strip()
    key = (_env("KEY") or "").strip()
    control = (_env("CONTROL_KEY") or "").strip()
    if not endpoint and not key:
        return None
    if not endpoint or not key:
        raise ValueError("DIYINFERENCE_ORCHESTRATOR_ENDPOINT and _KEY are both required")
    if not endpoint.endswith("/api/v1/report"):
        raise ValueError("DIYINFERENCE_ORCHESTRATOR_ENDPOINT must end in /api/v1/report")
    allow_http = (_env("ALLOW_HTTP") or "") in ("1", "true", "yes", "on")
    endpoint = _validate_url(endpoint, allow_http, "DIYINFERENCE_ORCHESTRATOR_ENDPOINT")
    interval = 30
    raw = (_env("INTERVAL") or "").strip()
    if raw:
        try:
            interval = int(raw)
        except ValueError as e:
            raise ValueError("DIYINFERENCE_ORCHESTRATOR_INTERVAL must be an integer") from e
        if interval <= 0:
            raise ValueError("DIYINFERENCE_ORCHESTRATOR_INTERVAL must be positive")
        if interval > MAX_INTERVAL:
            raise ValueError(
                f"DIYINFERENCE_ORCHESTRATOR_INTERVAL must be at most {MAX_INTERVAL} seconds")
    wait_error = ""
    wait = DEFAULT_COMMAND_WAIT
    try:
        wait = _command_wait_seconds()
    except ValueError as e:
        if control:
            wait_error = str(e)
    cfg = {
        "endpoint": endpoint,
        "key": key,
        "control_key": control,
        "interval": interval,
        "ca": (_env("CA") or "").strip(),
        "allow_http": allow_http,
        "command_wait": wait,
    }
    if wait_error:
        cfg["command_wait_error"] = wait_error
    return cfg


def commands_url(cfg):
    explicit = (_env("COMMANDS_ENDPOINT") or "").strip()
    url = explicit or (cfg["endpoint"][: -len("/report")] + "/commands")
    return _validate_url(url, bool(cfg.get("allow_http")), "orchestrator commands URL")


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _request(req, cfg, timeout=None):
    context = None
    if cfg.get("ca"):
        import ssl
        context = ssl.create_default_context(cafile=cfg["ca"])
    opener = request.build_opener(_NoRedirect(), request.HTTPSHandler(context=context))
    with opener.open(req, timeout=TIMEOUT if timeout is None else timeout) as resp:
        return resp.status, resp.read(1 << 20)


class _HTTPError(RuntimeError):
    def __init__(self, status, text, retry_after=None):
        super().__init__(f"HTTP {status}: {text}")
        self.status = status
        self.retry_after = retry_after


def _retry_after(value):
    if not value:
        return None
    text = str(value).strip()
    try:
        seconds = int(text)
    except ValueError:
        try:
            when = email.utils.parsedate_to_datetime(text)
        except (TypeError, ValueError, IndexError):
            return None
        if when is None:
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        seconds = (when - datetime.now(timezone.utc)).total_seconds()
    return max(1, min(int(seconds), MAX_RETRY_AFTER))


def _json_request(url, cfg, method="GET", body=None, key=None, timeout=None):
    data = None if body is None else json.dumps(body, separators=(",", ":")).encode()
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = "Bearer " + key
    req = request.Request(url, data=data, headers=headers, method=method)
    try:
        return _request(req, cfg, timeout=timeout)
    except error.HTTPError as e:
        text = e.read().decode("utf-8", "replace")[:300]
        retry = _retry_after(e.headers.get("Retry-After") if e.headers else None)
        raise _HTTPError(e.code, text, retry) from e


def _advertise_url(server):
    configured = (os.environ.get("DIY_INFERENCE_ADVERTISE_URL") or "").strip().rstrip("/")
    if configured:
        return configured
    port = getattr(server, "bind_port", None)
    if not port:
        return ""
    host = str(getattr(server, "bind_host", "") or "").strip()
    if host in ("", "0.0.0.0", "::"):
        try:
            host = socket.gethostbyname(socket.gethostname())
        except OSError:
            host = ""
        if not host or host.startswith("127."):
            host = "127.0.0.1"
    if ":" in host and not host.startswith("["):
        host = "[" + host + "]"
    return f"http://{host}:{port}"


def payload(server):
    now = datetime.now(timezone.utc)
    inf = server.stats.snapshot()
    host = stats.host_snapshot(getattr(server, "state_dir", ""))
    used = host.get("used_bytes", 0)
    total = host.get("total_bytes", 0)
    metrics = [
        {"key": "inference.requests", "label": "Inference requests", "unit": "count", "value": inf["requests"]},
        {"key": "inference.errors", "label": "Inference errors", "unit": "count", "value": inf["errors"]},
        {"key": "inference.avg_seconds", "label": "Average latency", "unit": "seconds", "value": round(inf["avg_ms"] / 1000, 4)},
        {"key": "inference.last_seconds", "label": "Last latency", "unit": "seconds", "value": round(inf["last_ms"] / 1000, 4)},
        {"key": "cpu.percent", "label": "CPU load", "unit": "percent", "value": round(min(100.0, 100.0 * host.get("load1", 0) / max(1, host.get("cpus", 1))), 1)},
        {"key": "mem.used_bytes", "label": "Memory used", "unit": "bytes", "value": int(used)},
        {"key": "mem.total_bytes", "label": "Memory total", "unit": "bytes", "value": int(total)},
    ]
    if host.get("disk_total_bytes"):
        metrics.append({"key": "storage.used_bytes", "label": "Storage used", "unit": "bytes", "value": int(host.get("disk_used_bytes", 0))})
        metrics.append({"key": "storage.total_bytes", "label": "Storage total", "unit": "bytes", "value": int(host["disk_total_bytes"])})
    face_service = getattr(server, "face", None)
    lpr_service = getattr(server, "lpr", None)
    face_ready = bool(face_service and face_service.available())
    lpr_ready = bool(lpr_service and lpr_service.available())
    states = [
        {"key": "converter", "label": "Converter", "value": "running" if server.converter is not None else "off",
         "severity": "ok" if server.converter is not None else "info"},
        {"key": "device", "label": "Device", "value": server.device, "severity": "info"},
        {"key": "model", "label": "Model", "value": os.path.basename(server.model), "severity": "info"},
        {"key": "face", "label": "Face models", "value": "ready" if face_ready else "unavailable",
         "severity": "ok" if face_ready else "warn"},
        {"key": "lpr", "label": "Plate models", "value": "ready" if lpr_ready else "unavailable",
         "severity": "ok" if lpr_ready else "warn"},
    ]
    entities = [{
        "id": "converter",
        "kind": "service",
        "name": "Converter",
        "health": "ok" if server.converter is not None else "unknown",
        "metrics": [],
        "states": [{"key": "state", "label": "State",
                    "value": "running" if server.converter is not None else "off",
                    "severity": "ok" if server.converter is not None else "info"}],
    }]
    return {
        "schema": SCHEMA,
        "collected_at": now.isoformat().replace("+00:00", "Z"),
        "kind": KIND,
        "instance": {
            "id": socket.gethostname(),
            "name": "diy-inference",
            "model": os.path.basename(server.model),
            "version": __version__,
            "address": _advertise_url(server),
            "uptime_seconds": inf["uptime_s"],
            "health": "ok" if inf["errors"] == 0 else "degraded",
        },
        "metrics": metrics,
        "states": states,
        "entities": entities,
        "capabilities": (["inference.restart", "settings.get", "settings.set",
                          "settings.restart"] +
                         (["inference.reboot"] if webui.reboot_supported() else []))
        if _control_key() else [],
    }


def _library_dir(state_dir):
    return os.path.abspath(os.path.expanduser(
        os.environ.get("DIY_INFERENCE_MODEL_LIBRARY") or os.path.join(state_dir, "models")))


def _dedupe(values):
    out = []
    for value in values:
        if value and value not in out:
            out.append(value)
    return out


def _library_kind(folder):
    try:
        with open(os.path.join(folder, "model.json"), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return ""
    return str(data.get("kind") or "") if isinstance(data, dict) else ""


def _detector_choices(state_dir, current):
    root = _library_dir(state_dir)
    values = [current] if current else []
    if os.path.isdir(root):
        for name in sorted(os.listdir(root)):
            full = os.path.join(root, name)
            if os.path.isfile(full) and name.lower().endswith((".rknn", ".onnx")) and \
                    not name.endswith(".rknn19.onnx"):
                values.append(full)
            elif os.path.isdir(full) and not name.startswith(".") and name != "face" and \
                    _library_kind(full) == "coco-detector":
                for model in sorted(os.listdir(full)):
                    if model.lower().endswith((".rknn", ".onnx")) and \
                            not model.endswith(".rknn19.onnx"):
                        values.append(os.path.join(full, model))
    return sorted(_dedupe(values))


def _lpr_choices(role, current):
    cache = "fast-plate-ocr" if role == "ocr" else "open-image-models"
    values = [current] if current else []
    root = os.path.join(os.path.expanduser("~"), ".cache", cache)
    if os.path.isdir(root):
        for name in sorted(os.listdir(root)):
            if os.path.isdir(os.path.join(root, name)):
                values.append(name)
    values = sorted(_dedupe(values))
    if "" not in values:
        values = [""] + values
    return values


def _face_choices(state_dir, current):
    root = _library_dir(state_dir)
    values = [current] if current else []
    if os.path.isdir(root):
        for base, dirs, names in os.walk(root):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            if face_mod.YUNET_FILE in names and face_mod.SFACE_FILE in names:
                values.append(base)
    return sorted(_dedupe(values))


def _current_model(server, key):
    state_dir = getattr(server, "state_dir", "")
    selected = model_selection.load(state_dir)
    if key in selected:
        return selected[key]
    if key == "DIY_INFERENCE_MODEL":
        return os.environ.get("DIY_INFERENCE_MODEL") or os.environ.get("DIYKEY_RAM_MODEL") or \
            getattr(server, "model", "")
    if key == "DIY_INFERENCE_FACE_MODELS":
        return os.environ.get("DIY_INFERENCE_FACE_MODELS") or \
            getattr(getattr(server, "face", None), "model_dir", "") or face_mod.default_model_dir()
    return os.environ.get(key, "")


def _model_field(key, label, kind, current, choices, help_text, placeholder=""):
    return {
        "key": key, "label": label, "kind": kind, "default": "",
        "help": help_text, "choices": choices, "min": None, "max": None,
        "secret": False, "advanced": False, "placeholder": placeholder, "unit": "",
        "value": current, "set": bool(current), "from_file": bool(current),
        "from_env": False,
    }


def _settings_snapshot(server):
    state_dir = getattr(server, "state_dir", "")
    detector = _current_model(server, "DIY_INFERENCE_MODEL")
    faces = _current_model(server, "DIY_INFERENCE_FACE_MODELS")
    lpr_detector = _current_model(server, "DIY_INFERENCE_LPR_DETECTOR_MODEL")
    lpr_ocr = _current_model(server, "DIY_INFERENCE_LPR_OCR_MODEL")
    fields = [
        _model_field("DIY_INFERENCE_MODEL", "Object detector", "select", detector,
                     _detector_choices(state_dir, detector),
                     "Shared detector for key and port clients in remote or shared mode."),
        _model_field("DIY_INFERENCE_FACE_MODELS", "Face models", "select", faces,
                     _face_choices(state_dir, faces),
                     "Folder with YuNet and SFace, shared through /faces and /face-embed."),
        _model_field("DIY_INFERENCE_LPR_DETECTOR_MODEL", "Plate detector", "select",
                     lpr_detector, _lpr_choices("detector", lpr_detector),
                     "Installed fast-alpr detector model; blank uses its default."),
        _model_field("DIY_INFERENCE_LPR_OCR_MODEL", "Plate OCR", "select", lpr_ocr,
                     _lpr_choices("ocr", lpr_ocr),
                     "Installed fast-alpr OCR model; blank uses its default."),
    ]
    selection = model_selection.load(state_dir)
    pending = sorted(key for key, value in selection.items()
                     if os.environ.get(key, "") != value)
    target = {
        "kind": "state", "instance": "inference", "env_file": model_selection.path(state_dir),
        "env_writable": os.access(state_dir, os.W_OK) if os.path.isdir(state_dir) else False,
        "restart": "systemctl restart diy-inference",
        "note": "Model choices are stored in the state directory and applied on restart.",
        "error": "", "pending": len(pending), "pending_keys": pending,
    }
    return {
        "modules": [{
            "id": "models", "name": "Models",
            "what": "Shared detector, face and LPR models used by key and port clients.",
            "code": "model_selection.py", "runs": "diy-inference",
            "needs": "installed model files", "build_note": "",
            "on": True, "ready": True, "enable": {"control": "none"}, "settings": fields,
        }],
        "system": [], "target": target, "pending": len(pending), "pending_keys": pending,
    }


def _settings_set(server, params):
    raw = params.get("values")
    if isinstance(raw, str):
        try:
            values = json.loads(raw)
        except ValueError:
            return None, "values must be a JSON object", False
    elif isinstance(raw, dict):
        values = raw
    else:
        return None, "values must be a JSON object", False
    if not isinstance(values, dict):
        return None, "values must be a JSON object", False
    unknown = sorted(set(values) - set(model_selection.SETTINGS))
    if unknown:
        return None, "unknown setting: " + ", ".join(unknown), False
    normalized = {}
    for key, raw_value in values.items():
        value = str(raw_value or "").strip()
        if key == "DIY_INFERENCE_MODEL":
            allowed = _detector_choices(getattr(server, "state_dir", ""),
                                        getattr(server, "model", ""))
            if not value or not os.path.isfile(value):
                return None, f"{key} must name an existing detector file", False
            if value not in allowed:
                return None, f"{key} must be an installed COCO detector model", False
        elif key == "DIY_INFERENCE_FACE_MODELS":
            missing = [name for name in (face_mod.YUNET_FILE, face_mod.SFACE_FILE)
                       if not os.path.isfile(os.path.join(value, name))]
            if not value or not os.path.isdir(value) or missing:
                return None, f"{key} must be a folder with YuNet and SFace", False
        elif key in ("DIY_INFERENCE_LPR_DETECTOR_MODEL", "DIY_INFERENCE_LPR_OCR_MODEL"):
            role = "detector" if "DETECTOR" in key else "ocr"
            current = _current_model(server, key)
            if value and value not in _lpr_choices(role, current):
                return None, f"{key} must be an installed fast-alpr model", False
        elif value and not re.fullmatch(r"[A-Za-z0-9_.:/@+=-]+", value):
            return None, f"{key} contains unsupported characters", False
        normalized[key] = value
    try:
        changed, _ = model_selection.save(getattr(server, "state_dir", ""), normalized)
    except (OSError, ValueError) as e:
        return None, f"cannot save model selection: {e}", False
    restart = bool(params.get("restart"))
    return {"changed": changed, "restart_requested": bool(restart and changed),
            "settings": _settings_snapshot(server)}, "", bool(restart and changed)


def _control_key():
    return (_env("CONTROL_KEY") or "").strip() or None


class Agent:
    def __init__(self, server):
        self.server = server
        self.cfg = None
        self.stop = threading.Event()
        self.threads = []
        self.seen_path = os.path.join(getattr(server, "state_dir", ""), "orchestrator-seen.json")
        self.seen_error = ""
        self.seen = self._load_seen()

    def _load_seen(self):
        try:
            with open(self.seen_path, encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as e:
            self.seen_error = str(e)
            return {}
        if not isinstance(data, dict):
            self.seen_error = "seen state is not an object"
            return {}
        return data

    def _save_seen(self):
        while len(self.seen) > 200:
            self.seen.pop(next(iter(self.seen)))
        os.makedirs(os.path.dirname(self.seen_path), mode=0o700, exist_ok=True)
        tmp = self.seen_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.seen, f, separators=(",", ":"))
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.seen_path)

    def start(self):
        try:
            self.cfg = config()
        except ValueError as e:
            log.warning("orchestrator disabled: %s", e)
            return
        if not self.cfg:
            return
        for target, name in ((self._report_loop, "inference-report"),
                             (self._control_loop, "inference-control")):
            thread = threading.Thread(target=target, daemon=True, name=name)
            thread.start()
            self.threads.append(thread)
        log.info("orchestrator reporting to %s", self.cfg["endpoint"])

    def _report_loop(self):
        while not self.stop.is_set():
            try:
                status, body = _json_request(self.cfg["endpoint"], self.cfg,
                                             method="POST", body=payload(self.server),
                                             key=self.cfg["key"])
                if status >= 300:
                    raise RuntimeError(f"HTTP {status}: {body[:120]!r}")
            except Exception as e:  # noqa: BLE001 - keep reporting after an outage
                log.warning("report failed: %s", e)
            self.stop.wait(self.cfg["interval"])

    def _control_loop(self):
        key = self.cfg.get("control_key")
        if not key:
            return
        try:
            url = commands_url(self.cfg)
            wait_seconds = _command_wait_seconds(self.cfg.get("command_wait"))
        except ValueError as e:
            log.warning("control disabled: %s", e)
            return
        if self.cfg.get("command_wait_error"):
            log.warning("control disabled: %s", self.cfg["command_wait_error"])
            return
        poll_url = url + ("&" if "?" in url else "?") + f"wait={wait_seconds}s"
        poll_timeout = max(TIMEOUT, wait_seconds + 5)
        backoff = POLL_S
        while not self.stop.is_set():
            try:
                status, body = _json_request(poll_url, self.cfg, key=key, timeout=poll_timeout)
            except _HTTPError as e:
                if e.status in (401, 403):
                    log.warning("control: unauthorized; check the control key")
                    self.stop.wait(300)
                    continue
                if e.status == 422:
                    log.warning("control: integration is not installed; retrying in 60s")
                    self.stop.wait(60)
                    continue
                if e.status in (429, 503):
                    wait = e.retry_after or (POLL_S if e.status == 429 else 60.0)
                    log.warning("control: HTTP %d; retrying in %ss", e.status, wait)
                    self.stop.wait(wait)
                    continue
                log.warning("control poll failed: %s", e)
                self.stop.wait(max(1.0, backoff * random.uniform(0.8, 1.2)))
                backoff = min(backoff * 2, 60.0)
                continue
            except Exception as e:  # noqa: BLE001
                log.warning("control poll failed: %s", e)
                self.stop.wait(max(1.0, backoff * random.uniform(0.8, 1.2)))
                backoff = min(backoff * 2, 60.0)
                continue
            backoff = POLL_S
            if status == 204 or not body.strip():
                continue
            try:
                answer = json.loads(body)
                command = answer.get("command") if isinstance(answer, dict) and "command" in answer else answer
                if isinstance(command, dict) and command.get("id"):
                    self._handle(command, url, key)
            except Exception as e:  # noqa: BLE001
                log.warning("control command failed: %s", e)

    def _post_result(self, url, key, cid, status, result, error_text):
        result_url = url.rstrip("/") + "/" + parse.quote(cid, safe="") + "/result"
        try:
            _json_request(result_url, self.cfg, method="POST", key=key, body={
                "status": status, "result": result or {}, "error": error_text or "",
            })
        except Exception as e:  # noqa: BLE001
            log.warning("result post failed: %s", e)

    def _handle(self, command, url, key):
        cid = str(command["id"])
        stored = self.seen.get(cid)
        if isinstance(stored, dict):
            self._post_result(url, key, cid, stored.get("status", "succeeded"),
                              stored.get("result") or {}, stored.get("error") or "")
            return

        action = str(command.get("action") or "")
        if action in ("inference.restart", "inference.reboot", "settings.get",
                      "settings.set", "settings.restart") and self.seen_error:
            self._post_result(url, key, cid, "failed", {},
                              f"state_unreadable: {self.seen_error}")
            return

        params = command.get("params") or {}
        result = {}
        error_text = ""
        delay_exit = False
        run_reboot = False
        try:
            if action == "inference.restart":
                result = {"restarting": True}
                delay_exit = True
            elif action == "inference.reboot":
                if str(params.get("confirm") or "") != "reboot":
                    error_text = "reboot needs confirm=reboot"
                elif not webui.reboot_supported():
                    error_text = "reboot is only supported on Linux with systemd"
                else:
                    result = {"rebooting": True}
                    run_reboot = True
            elif action == "settings.get":
                result = {"settings": _settings_snapshot(self.server)}
            elif action == "settings.restart":
                result = {"restart_requested": True}
                delay_exit = True
            elif action == "settings.set":
                result, error_text, delay_exit = _settings_set(self.server, params)
                result = result or {}
            else:
                error_text = f"unsupported_action: {action}"

            status = "failed" if error_text else "succeeded"
            self.seen[cid] = {"status": status, "result": result, "error": error_text}
            try:
                self._save_seen()
            except OSError as e:
                self.seen.pop(cid, None)
                self._post_result(url, key, cid, "failed", {}, f"state_not_writable: {e}")
                return

            if run_reboot:
                try:
                    subprocess.run(["systemctl", "--no-block", "reboot"], check=True, timeout=10)
                except (OSError, subprocess.SubprocessError) as e:
                    status = "failed"
                    error_text = f"reboot failed: {e}"
                    result = {}
                    self.seen[cid] = {"status": status, "result": result, "error": error_text}
                    try:
                        self._save_seen()
                    except OSError:
                        pass
                    self._post_result(url, key, cid, status, result, error_text)
                    return
        except Exception as e:  # noqa: BLE001 - answer the command instead of retrying forever
            log.warning("control command %s failed: %s", cid, e)
            status = "failed"
            error_text = f"internal error: {e}"
            result = {}
            self.seen[cid] = {"status": status, "result": result, "error": error_text}
            try:
                self._save_seen()
            except OSError as save_err:
                self.seen.pop(cid, None)
                self._post_result(url, key, cid, "failed", {}, f"state_not_writable: {save_err}")
                return
            self._post_result(url, key, cid, status, result, error_text)
            return

        self._post_result(url, key, cid, status, result, error_text)
        if error_text:
            return
        if delay_exit:
            threading.Timer(0.5, lambda: webui._exit(self.server)).start()
