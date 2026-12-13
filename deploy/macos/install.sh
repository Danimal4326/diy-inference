#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# Install or update diy-inference for the current macOS user.
set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO=$(CDPATH= cd -- "$HERE/../.." && pwd)
DIR=${DIY_INFERENCE_DIR:-$HOME/.local/opt/diy-inference}
STATE=${DIY_INFERENCE_STATE_DIR:-"$HOME/Library/Application Support/diy-inference"}
PLIST=$HOME/Library/LaunchAgents/com.hutchx86.diy-inference.plist

install -d -m 0755 "$DIR" "$(dirname "$PLIST")"
install -d -m 0700 "$STATE"
cp -a "$REPO/diy_inference" "$DIR/"
cp -a "$REPO/tools" "$DIR/"
install -m 0644 "$REPO/pyproject.toml" "$DIR/"
install -m 0644 "$REPO/README.md" "$DIR/"
if [ ! -x "$DIR/.venv/bin/python" ]; then
    python3 -m venv "$DIR/.venv"
fi
"$DIR/.venv/bin/pip" install --disable-pip-version-check -e "$DIR"
sed -e "s|__PYTHON__|$DIR/.venv/bin/python|g" \
    -e "s|__MODEL__|${DIY_INFERENCE_MODEL:-$STATE/models/yolov9-s-320.onnx}|g" \
    -e "s|__STATE__|$STATE|g" \
    "$HERE/com.hutchx86.diy-inference.plist" > "$PLIST"
launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "installed $PLIST"
