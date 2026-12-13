#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# Install or update diy-inference on a Linux host. Idempotent; it never removes
# models, jobs or the service's state.
set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO=$(CDPATH= cd -- "$HERE/../.." && pwd)
DIR=${DIY_INFERENCE_DIR:-/opt/diy-inference}
CONF=${DIY_INFERENCE_CONF:-/etc/diy-inference}

[ "$(id -u)" -eq 0 ] || { echo "install: run as root" >&2; exit 2; }
install -d -m 0755 "$DIR" "$CONF"
install -d -m 0700 "${DIY_INFERENCE_STATE_DIR:-/var/lib/diy-inference}"
cp -a "$REPO/diy_inference" "$DIR/"
cp -a "$REPO/tools" "$DIR/"
install -m 0644 "$REPO/pyproject.toml" "$DIR/"
install -m 0644 "$REPO/README.md" "$DIR/"
if [ ! -x "$DIR/.venv/bin/python" ]; then
    python3 -m venv "$DIR/.venv"
fi
"$DIR/.venv/bin/pip" install --disable-pip-version-check -e "$DIR"
install -m 0644 "$HERE/diy-inference.service" /etc/systemd/system/diy-inference.service
if [ ! -f "$CONF/env" ]; then
    install -m 0600 /dev/null "$CONF/env"
fi
systemctl daemon-reload
systemctl enable --now diy-inference.service
systemctl --no-pager --full status diy-inference.service
