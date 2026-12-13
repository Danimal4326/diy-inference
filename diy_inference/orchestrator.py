# SPDX-License-Identifier: AGPL-3.0-or-later
"""Report diy-inference to a diy-orchestrator and execute its control actions."""
import json
import logging
import os
import socket
import subprocess
import threading
import ipaddress
from datetime import datetime, timezone
from urllib import error, parse, request

from . import __version__, stats, webui

log = logging.getLogger("diy_inference.orchestrator")

SCHEMA = "diy.info/v1"
KIND = "diy-inference"
PREFIX = "DIYINFERENCE_ORCHESTRATOR_"
LEGACY = "DIY_ORCHESTRATOR_"
CAPABILITIES = ("inference.restart", "inference.reboot")
POLL_S = 5.0
TIMEOUT = 10.0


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
    parts = parse.urlsplit(endpoint)
    if parts.scheme not in ("http", "https"):
        raise ValueError("DIYINFERENCE_ORCHESTRATOR_ENDPOINT must use http or https")
    if parts.scheme != "https" and not allow_http:
        host = parts.hostname or ""
        private = False
        try:
            addr = ipaddress.ip_address(host)
            private = addr.is_loopback or addr.is_private
        except ValueError:
            private = host in ("localhost",)
        if not private:
            raise ValueError("use https for a remote orchestrator, or set ALLOW_HTTP=1")
    interval = 30
    raw = (_env("INTERVAL") or "").strip()
    if raw:
        interval = int(raw)
        if interval <= 0:
            raise ValueError("DIYINFERENCE_ORCHESTRATOR_INTERVAL must be positive")
    return {
        "endpoint": endpoint,
        "key": key,
        "control_key": control,
        "interval": interval,
        "ca": (_env("CA") or "").strip(),
        "allow_http": allow_http,
    }


def commands_url(cfg):
    explicit = (_env("COMMANDS_ENDPOINT") or "").strip()
    url = explicit or (cfg["endpoint"][: -len("/report")] + "/commands")
    parts = parse.urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise ValueError("orchestrator commands URL must use http or https")
    if parts.scheme == "http" and not cfg.get("allow_http"):
        host = parts.hostname or ""
        try:
            private = ipaddress.ip_address(host).is_loopback or ipaddress.ip_address(host).is_private
        except ValueError:
            private = host == "localhost"
        if not private:
            raise ValueError("use https for the orchestrator commands URL")
    return url


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _request(req, cfg):
    context = None
    if cfg.get("ca"):
        import ssl
        context = ssl.create_default_context(cafile=cfg["ca"])
    opener = request.build_opener(_NoRedirect(), request.HTTPSHandler(context=context))
    with opener.open(req, timeout=TIMEOUT) as resp:
        return resp.status, resp.read(1 << 20)


def _json_request(url, cfg, method="GET", body=None, key=None):
    data = None if body is None else json.dumps(body, separators=(",", ":")).encode()
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = "Bearer " + key
    req = request.Request(url, data=data, headers=headers, method=method)
    try:
        return _request(req, cfg)
    except error.HTTPError as e:
        text = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"HTTP {e.code}: {text}") from e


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
    states = [
        {"key": "converter", "label": "Converter", "value": "running" if server.converter is not None else "off",
         "severity": "ok" if server.converter is not None else "info"},
        {"key": "device", "label": "Device", "value": server.device, "severity": "info"},
        {"key": "model", "label": "Model", "value": os.path.basename(server.model), "severity": "info"},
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
            "uptime_seconds": inf["uptime_s"],
            "health": "ok" if inf["errors"] == 0 else "degraded",
        },
        "metrics": metrics,
        "states": states,
        "entities": entities,
        "capabilities": (["inference.restart"] + (["inference.reboot"] if webui.reboot_supported() else []))
        if _control_key() else [],
    }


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
        except ValueError as e:
            log.warning("control disabled: %s", e)
            return
        while not self.stop.is_set():
            try:
                status, body = _json_request(url, self.cfg, key=key)
                if status == 204 or not body.strip():
                    pass
                else:
                    answer = json.loads(body)
                    command = answer.get("command") if isinstance(answer, dict) and "command" in answer else answer
                    if isinstance(command, dict) and command.get("id"):
                        self._handle(command, url, key)
            except Exception as e:  # noqa: BLE001
                log.warning("control poll failed: %s", e)
            self.stop.wait(POLL_S)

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
        if action in ("inference.restart", "inference.reboot") and self.seen_error:
            self._post_result(url, key, cid, "failed", {},
                              f"state_unreadable: {self.seen_error}")
            return

        params = command.get("params") or {}
        result = {}
        error_text = ""
        delay_exit = False
        run_reboot = False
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

        self._post_result(url, key, cid, status, result, error_text)
        if error_text:
            return
        if delay_exit:
            threading.Timer(0.5, lambda: webui._exit(self.server)).start()
