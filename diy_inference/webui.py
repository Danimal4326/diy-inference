# SPDX-License-Identifier: AGPL-3.0-or-later
"""Small console for one diy-inference process."""
import hmac
import os
import platform
import secrets
import shutil
import subprocess
import threading
import time
from urllib.parse import urlsplit

from . import __version__, converter, stats

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_RUN_JOB = "/opt/diy-inference/tools/model_export/run_job.py"


def _asset(name):
    with open(os.path.join(HERE, name), "rb") as f:
        return f.read()


def index(csrf, model):
    text = _asset("webui.html").decode("utf-8")
    import html
    return (text.replace("{{CSRF}}", csrf)
                .replace("{{MODEL}}", html.escape(model))
                .replace("{{MODEL_NAME}}", html.escape(os.path.basename(model or "") or "model"))
                .replace("{{VERSION}}", __version__)).encode("utf-8")


def converter_paths():
    python = (os.environ.get("DIY_INFERENCE_CONVERT_PYTHON") or "").strip()
    run_job = (os.environ.get("DIY_INFERENCE_RUN_JOB") or DEFAULT_RUN_JOB).strip()
    return python, run_job


def _service_status(service):
    if service is None:
        return {"available": False, "error": "not configured"}
    status_fn = getattr(service, "status", None)
    if callable(status_fn):
        try:
            data = status_fn()
        except Exception as e:  # noqa: BLE001 - a broken optional service must not hide the page
            return {"available": False, "error": str(e)}
        if isinstance(data, dict):
            return data
    try:
        available = bool(service.available())
    except Exception as e:  # noqa: BLE001
        return {"available": False, "error": str(e)}
    return {"available": available, "error": ""}


def converter_status(server):
    python, run_job = converter_paths()
    proc = getattr(server, "converter", None)
    state_dir = getattr(server, "state_dir", "")
    jobs, jobs_error, heartbeat = [], "", False
    try:
        heartbeat = converter.converter_alive(converter.jobs_root(state_dir))
        jobs = converter.recent(state_dir, n=10)
    except Exception as e:  # noqa: BLE001 - a broken jobs folder must not hide the page
        jobs_error = str(e)
    if proc is not None:
        poll = getattr(proc, "poll", None)
        rc, poll_error = None, ""
        if callable(poll):
            try:
                rc = poll()
            except Exception as e:  # noqa: BLE001
                poll_error = str(e)
        if poll_error:
            state, running, reason = "stopped", False, f"converter status failed: {poll_error}"
        elif rc is None:
            state, running, reason = "running", True, ""
        else:
            state, running, reason = "stopped", False, f"converter exited with code {rc}"
    elif not python:
        state, running, reason = "disabled", False, "DIY_INFERENCE_CONVERT_PYTHON is unset"
    elif not os.path.exists(python) or not os.path.exists(run_job):
        missing = python if not os.path.exists(python) else run_job
        state, running, reason = "misconfigured", False, f"{missing} is missing"
    else:
        state, running, reason = "stopped", False, "converter process is not running"
    return {"state": state, "running": running, "reason": reason,
            "heartbeat": heartbeat, "jobs": jobs, "jobs_error": jobs_error}


def status(server):
    body = {
        "ok": True,
        "service": "diy-inference",
        "api": 1,
        "version": __version__,
        "model": server.model,
        "device": server.device,
        "face": _service_status(getattr(server, "face", None)),
        "lpr": _service_status(getattr(server, "lpr", None)),
        "converter": server.converter is not None,
        "converter_info": converter_status(server),
        "bind": server.bind_host,
        "port": server.bind_port,
        "pid": os.getpid(),
        "host": stats.host_snapshot(getattr(server, "state_dir", "")),
        "inference": server.stats.snapshot(),
        "controls": {
            "restart": True,
            "reboot": reboot_supported(),
        },
    }
    return body


def activity(server):
    return {"events": server.stats.snapshot()["recent"]}


def _host_ok(handler, server):
    raw = handler.headers.get("Host") or ""
    try:
        host = (urlsplit("//" + raw).hostname or "").lower()
    except ValueError:
        return False
    allowed = {"127.0.0.1", "localhost", "::1", (server.bind_host or "").lower()}
    extra = os.environ.get("DIY_INFERENCE_UI_HOSTS", "")
    allowed.update(x.strip().lower() for x in extra.split(",") if x.strip())
    return host in allowed


def authorize(handler, server):
    if not _host_ok(handler, server):
        return "unexpected Host header", 421
    if handler.headers.get("X-CSRF-Token", "") != server.csrf:
        return "invalid CSRF token", 403
    if server.token:
        supplied = (handler.headers.get("X-UI-Token")
                    or handler.headers.get("Authorization", ""))
        if supplied.startswith("Bearer "):
            supplied = supplied[len("Bearer "):]
        try:
            if not hmac.compare_digest(supplied, server.token):
                return "access token required", 401
        except TypeError:
            return "access token required", 401
    return None, 200


def reboot_supported():
    return (platform.system() == "Linux"
            and shutil.which("systemctl") is not None
            and os.path.isdir("/run/systemd/system"))


def _exit(server):
    proc = getattr(server, "converter", None)
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            proc.kill()
    os._exit(1)


def control(server, body):
    action = body.get("action") if isinstance(body, dict) else ""
    if action == "restart":
        threading.Timer(0.2, lambda: _exit(server)).start()
        return 200, {"ok": True, "action": "restart", "message": "restarting"}
    if action == "reboot":
        if body.get("confirm") != "reboot":
            return 400, {"error": "reboot needs confirm=reboot"}
        if not reboot_supported():
            return 501, {"error": "reboot is only supported on Linux with systemd"}
        try:
            subprocess.run(["systemctl", "--no-block", "reboot"], check=True, timeout=10)
        except (OSError, subprocess.SubprocessError) as e:
            return 500, {"error": f"reboot failed: {e}"}
        return 200, {"ok": True, "action": "reboot", "message": "rebooting"}
    return 400, {"error": "unknown action"}


def csrf_token():
    return secrets.token_hex(16)
