# SPDX-License-Identifier: AGPL-3.0-or-later
"""Regression tests for orchestrator HTTP error handling and command failures."""
import tempfile
import threading
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from diy_inference import orchestrator


class _StatusHandler(BaseHTTPRequestHandler):
    status = 429
    retry_after = None

    def do_GET(self):  # noqa: N802
        self.send_response(self.status)
        if self.retry_after:
            self.send_header("Retry-After", str(self.retry_after))
        self.end_headers()
        self.wfile.write(b"slow down")

    def log_message(self, *args):
        pass


def _status_server(status, retry_after=None):
    handler = type("Handler", (_StatusHandler,), {
        "status": status, "retry_after": retry_after,
    })
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


class _Stop:
    def __init__(self):
        self.done = False
        self.waits = []

    def is_set(self):
        return self.done

    def wait(self, seconds):
        self.waits.append(seconds)
        self.done = True


class TestControlErrors(unittest.TestCase):
    def _agent(self, d, command_wait=5):
        agent = orchestrator.Agent(types.SimpleNamespace(state_dir=d))
        agent.cfg = {
            "endpoint": "https://orch.example/api/v1/report",
            "key": "diyo_report", "control_key": "diyo_control",
            "interval": 30, "ca": "", "allow_http": True,
            "command_wait": command_wait,
        }
        agent.stop = _Stop()
        return agent

    def test_429_honours_retry_after(self):
        server, base = _status_server(429, retry_after=7)
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        with tempfile.TemporaryDirectory() as d:
            agent = self._agent(d)
            with mock.patch.object(orchestrator, "commands_url", return_value=base + "/commands"):
                agent._control_loop()
        self.assertEqual(agent.stop.waits, [7])

    def test_retry_after_accepts_http_date(self):
        from datetime import datetime, timedelta, timezone
        import email.utils
        future = datetime.now(timezone.utc) + timedelta(seconds=30)
        seconds = orchestrator._retry_after(email.utils.format_datetime(future, usegmt=True))
        self.assertIsNotNone(seconds)
        self.assertGreaterEqual(seconds, 1)
        self.assertLessEqual(seconds, 31)
        self.assertIsNone(orchestrator._retry_after("not-a-date"))

    def test_401_waits_long_before_retrying(self):
        server, base = _status_server(401)
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        with tempfile.TemporaryDirectory() as d:
            agent = self._agent(d)
            with mock.patch.object(orchestrator, "commands_url", return_value=base + "/commands"):
                agent._control_loop()
        self.assertEqual(agent.stop.waits, [300])

    def test_command_exception_posts_failed_result(self):
        with tempfile.TemporaryDirectory() as d:
            agent = self._agent(d)
            posts = []
            with mock.patch.object(orchestrator, "_settings_snapshot",
                                   side_effect=PermissionError("unreadable")), \
                    mock.patch.object(agent, "_post_result",
                                      side_effect=lambda *a: posts.append(a)):
                agent._handle({"id": "cmd-1", "action": "settings.get"},
                              "https://orch.example/api/v1/commands", "diyo_control")
        self.assertEqual(posts[0][2], "cmd-1")
        self.assertEqual(posts[0][3], "failed")
        self.assertIn("internal error", posts[0][5])
        self.assertEqual(agent.seen["cmd-1"]["status"], "failed")


if __name__ == "__main__":
    unittest.main()
