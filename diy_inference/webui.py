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

from . import __version__, stats

HERE = os.path.dirname(os.path.abspath(__file__))


def _asset(name):
    with open(os.path.join(HERE, name), "rb") as f:
        return f.read()


def index(csrf, model):
    text = _asset("webui.html").decode("utf-8")
    import html
    return (text.replace("{{CSRF}}", csrf)
                .replace("{{MODEL}}", html.escape(model))
                .replace("{{VERSION}}", __version__)).encode("utf-8")


def status(server):
    body = {
        "ok": True,
        "service": "diy-inference",
        "api": 1,
        "version": __version__,
        "model": server.model,
        "device": server.device,
        "converter": server.converter is not None,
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
