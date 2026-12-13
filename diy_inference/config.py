# SPDX-License-Identifier: AGPL-3.0-or-later
"""Configuration and paths shared by the daemon and converter."""
import os


def default_state_dir():
    explicit = os.environ.get("DIY_INFERENCE_STATE_DIR")
    if explicit:
        return os.path.expanduser(explicit)
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return os.path.join(base, "diy-inference")


def state_dir_path():
    return default_state_dir()


def model_path(setting, what=""):
    path = (os.environ.get("DIY_INFERENCE_MODEL")
            or os.environ.get(setting) or "").strip()
    if path:
        return os.path.expanduser(path)
    return ""


def torch_threads():
    raw = os.environ.get("DIY_INFERENCE_THREADS")
    if raw:
        try:
            return max(1, int(raw))
        except ValueError:
            pass
    return min(8, os.cpu_count() or 1)


def token(value="", path=""):
    """Read the bearer token from a value, the environment or a token file."""
    raw = (value or os.environ.get("DIY_INFERENCE_TOKEN") or "").strip()
    if raw:
        return raw
    token_path = (path or os.environ.get("DIY_INFERENCE_TOKEN_FILE") or "").strip()
    if not token_path:
        return ""
    try:
        with open(os.path.expanduser(token_path), encoding="utf-8") as f:
            return f.read().strip()
    except OSError as e:
        raise ValueError(f"cannot read DIY_INFERENCE_TOKEN_FILE {token_path}: {e}") from e
