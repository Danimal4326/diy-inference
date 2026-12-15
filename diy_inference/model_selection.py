# SPDX-License-Identifier: AGPL-3.0-or-later
"""Persist the shared detector, face and LPR model choices across restarts.

The process environment remains the fallback for installs that have not selected
anything through the orchestrator. A selection is applied at startup before the
server reads the environment.
"""
import json
import os

SETTINGS = (
    "DIY_INFERENCE_MODEL",
    "DIY_INFERENCE_FACE_MODELS",
    "DIY_INFERENCE_LPR_DETECTOR_MODEL",
    "DIY_INFERENCE_LPR_OCR_MODEL",
)
FILE_NAME = "model-selection.json"


def path(state_dir):
    return os.path.join(state_dir, FILE_NAME)


def load(state_dir):
    try:
        with open(path(state_dir), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {key: value for key, value in data.items()
            if key in SETTINGS and isinstance(value, str) and value}


def save(state_dir, updates):
    """Apply a partial selection update atomically; a blank value removes the override."""
    data = load(state_dir)
    changed = []
    for key, value in updates.items():
        if key not in SETTINGS:
            raise ValueError(f"unknown model setting {key}")
        value = str(value or "").strip()
        if value:
            if data.get(key) != value:
                data[key] = value
                changed.append(key)
        elif key in data:
            del data[key]
            changed.append(key)
    os.makedirs(state_dir, mode=0o700, exist_ok=True)
    target = path(state_dir)
    tmp = target + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write("\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, target)
    return changed, data


def apply(state_dir):
    """Set the process environment from the persisted selection."""
    for key, value in load(state_dir).items():
        os.environ[key] = value
