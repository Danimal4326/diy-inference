# SPDX-License-Identifier: AGPL-3.0-or-later
"""In-process counters and host readings for the console and orchestrator."""
import os
import shutil
import threading
import time
from collections import Counter, deque

MAX_RECENT = 50
MAX_LABELS = 12


def _meminfo():
    total = available = None
    try:
        with open("/proc/meminfo", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    total = int(line.split()[1]) * 1024
                elif line.startswith("MemAvailable:"):
                    available = int(line.split()[1]) * 1024
    except OSError:
        pass
    if total is None:
        return {}
    used = total - (available if available is not None else 0)
    return {"total_bytes": total, "used_bytes": max(0, used)}


def host_snapshot(state_dir=""):
    out = {}
    try:
        load = os.getloadavg()
    except OSError:
        load = (0.0, 0.0, 0.0)
    out["load1"], out["load5"], out["load15"] = (round(v, 2) for v in load)
    out["cpus"] = os.cpu_count() or 1
    out.update(_meminfo())
    try:
        usage = shutil.disk_usage(state_dir or ".")
        out["disk_total_bytes"] = usage.total
        out["disk_used_bytes"] = usage.used
    except OSError:
        pass
    return out


class Stats:
    def __init__(self):
        self.started = time.time()
        self.lock = threading.Lock()
        self.requests = 0
        self.errors = 0
        self.total_ms = 0.0
        self.last_ms = 0.0
        self.labels = Counter()
        self.by_kind = Counter()
        self.recent = deque(maxlen=MAX_RECENT)

    def record(self, detections=(), elapsed_ms=0.0, error="", kind="infer"):
        labels = [str(d.get("label") or "") for d in detections
                  if isinstance(d, dict) and d.get("label")]
        kind = str(kind or "infer")
        with self.lock:
            self.requests += 1
            self.total_ms += max(0.0, elapsed_ms)
            self.last_ms = max(0.0, elapsed_ms)
            if error:
                self.errors += 1
            self.labels.update(labels)
            self.by_kind[kind] += 1
            self.recent.appendleft({
                "at": time.time(),
                "ms": round(max(0.0, elapsed_ms), 1),
                "kind": kind,
                "labels": labels,
                "error": str(error)[:200],
            })

    def snapshot(self):
        with self.lock:
            return {
                "started": self.started,
                "uptime_s": int(time.time() - self.started),
                "requests": self.requests,
                "errors": self.errors,
                "total_ms": round(self.total_ms, 1),
                "avg_ms": round(self.total_ms / self.requests, 1) if self.requests else 0.0,
                "last_ms": round(self.last_ms, 1),
                "labels": self.labels.most_common(MAX_LABELS),
                "by_kind": dict(self.by_kind),
                "recent": list(self.recent),
            }
