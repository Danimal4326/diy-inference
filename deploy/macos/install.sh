#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# Install or update diy-inference for the current macOS user. Idempotent.
# macOS runs this as a per-user LaunchAgent; Linux runs it as a host service.
set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO=$(CDPATH= cd -- "$HERE/../.." && pwd)
DIR=${DIY_INFERENCE_DIR:-$HOME/.local/opt/diy-inference}
STATE=${DIY_INFERENCE_STATE_DIR:-"$HOME/Library/Application Support/diy-inference"}
BIND=${DIY_INFERENCE_BIND:-127.0.0.1}
PORT=${DIY_INFERENCE_PORT:-8090}
MODEL=${DIY_INFERENCE_MODEL:-}
FACE_MODELS=${DIY_INFERENCE_FACE_SOURCE:-}
TOKEN=${DIY_INFERENCE_TOKEN:-}
DEVICE=${DIY_INFERENCE_DEVICE:-}
PLIST=$HOME/Library/LaunchAgents/com.hutchx86.diy-inference.plist
NO_START=0
SKIP_CONVERTER=0

usage() {
    cat <<EOF
usage: install.sh --model PATH [--face-models DIR] [--bind ADDR] [--port PORT]
                  [--token VALUE] [--device NAME] [--no-start] [--skip-converter]
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --model) MODEL=$2; shift 2 ;;
        --face-models) FACE_MODELS=$2; shift 2 ;;
        --bind) BIND=$2; shift 2 ;;
        --port) PORT=$2; shift 2 ;;
        --token) TOKEN=$2; shift 2 ;;
        --device) DEVICE=$2; shift 2 ;;
        --no-start) NO_START=1; shift ;;
        --skip-converter) SKIP_CONVERTER=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "install: unknown option $1" >&2; usage >&2; exit 2 ;;
    esac
done

[ -n "$MODEL" ] || { echo "install: --model or DIY_INFERENCE_MODEL is required" >&2; exit 2; }

install -d -m 0755 "$DIR" "$(dirname "$PLIST")"
install -d -m 0700 "$STATE" "$STATE/models" "$STATE/convert-jobs"

case "$MODEL" in
    /*) ;;
    *) MODEL=$(CDPATH= cd -- "$(dirname -- "$MODEL")" && pwd)/$(basename "$MODEL") ;;
esac
[ -f "$MODEL" ] || { echo "install: model not found: $MODEL" >&2; exit 2; }
BASE=$(basename "$MODEL")
DEST=$STATE/models/$BASE
if [ ! "$MODEL" -ef "$DEST" ]; then
    cp -L "$MODEL" "$DEST"
fi
case "$MODEL" in
    *.[rR][kK][nN][nN])
        TARGET=$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$MODEL") || exit 2
        SIDE=$TARGET.json
        [ -f "$SIDE" ] || SIDE=$MODEL.json
        [ -f "$SIDE" ] || { echo "install: RKNN sidecar missing: $SIDE" >&2; exit 2; }
        if [ ! "$SIDE" -ef "$DEST.json" ]; then cp -L "$SIDE" "$DEST.json"; fi
        ;;
esac
MODEL=$DEST
if [ -n "$FACE_MODELS" ]; then
    [ -d "$FACE_MODELS" ] || { echo "install: face models dir not found: $FACE_MODELS" >&2; exit 2; }
    install -d -m 0700 "$STATE/models/face"
    for name in face_detection_yunet_2023mar.onnx face_recognition_sface_2021dec.onnx; do
        [ -f "$FACE_MODELS/$name" ] || { echo "install: missing $FACE_MODELS/$name" >&2; exit 2; }
        cp -L "$FACE_MODELS/$name" "$STATE/models/face/$name"
    done
fi

umask 077
TOKEN_REQUIRED=0
case "$BIND" in
    127.0.0.1|::1|localhost) ;;
    *) TOKEN_REQUIRED=1 ;;
esac
[ -n "$TOKEN" ] && TOKEN_REQUIRED=1
if [ "$TOKEN_REQUIRED" -eq 1 ]; then
    if [ -n "$TOKEN" ]; then
        printf '%s\n' "$TOKEN" > "$STATE/token"
    elif [ ! -s "$STATE/token" ]; then
        if command -v openssl >/dev/null 2>&1; then
            openssl rand -hex 32 > "$STATE/token"
        else
            od -An -N32 -tx1 /dev/urandom | tr -d ' \n' > "$STATE/token"
        fi
    fi
    chmod 0600 "$STATE/token"
    TOKEN_FILE=$STATE/token
else
    TOKEN=""
    TOKEN_FILE=""
fi

ACCEL=${DIY_INFERENCE_ACCEL:-}
THREADS=${DIY_INFERENCE_THREADS:-}
ORCH_ENDPOINT=${DIYINFERENCE_ORCHESTRATOR_ENDPOINT:-}
ORCH_KEY=${DIYINFERENCE_ORCHESTRATOR_KEY:-}
ORCH_CONTROL=${DIYINFERENCE_ORCHESTRATOR_CONTROL_KEY:-}
ORCH_INTERVAL=${DIYINFERENCE_ORCHESTRATOR_INTERVAL:-}
ORCH_CA=${DIYINFERENCE_ORCHESTRATOR_CA:-}
ORCH_HTTP=${DIYINFERENCE_ORCHESTRATOR_ALLOW_HTTP:-}
ORCH_COMMANDS=${DIYINFERENCE_ORCHESTRATOR_COMMANDS_ENDPOINT:-}
if [ -f "$PLIST" ] && command -v plutil >/dev/null 2>&1; then
    [ -z "$DEVICE" ] && DEVICE=$(plutil -extract EnvironmentVariables.DIY_INFERENCE_DEVICE raw -o - "$PLIST" 2>/dev/null || true)
    [ -z "$ACCEL" ] && ACCEL=$(plutil -extract EnvironmentVariables.DIY_INFERENCE_ACCEL raw -o - "$PLIST" 2>/dev/null || true)
    [ -z "$THREADS" ] && THREADS=$(plutil -extract EnvironmentVariables.DIY_INFERENCE_THREADS raw -o - "$PLIST" 2>/dev/null || true)
    [ -z "$ORCH_ENDPOINT" ] && ORCH_ENDPOINT=$(plutil -extract EnvironmentVariables.DIYINFERENCE_ORCHESTRATOR_ENDPOINT raw -o - "$PLIST" 2>/dev/null || true)
    [ -z "$ORCH_KEY" ] && ORCH_KEY=$(plutil -extract EnvironmentVariables.DIYINFERENCE_ORCHESTRATOR_KEY raw -o - "$PLIST" 2>/dev/null || true)
    [ -z "$ORCH_CONTROL" ] && ORCH_CONTROL=$(plutil -extract EnvironmentVariables.DIYINFERENCE_ORCHESTRATOR_CONTROL_KEY raw -o - "$PLIST" 2>/dev/null || true)
    [ -z "$ORCH_INTERVAL" ] && ORCH_INTERVAL=$(plutil -extract EnvironmentVariables.DIYINFERENCE_ORCHESTRATOR_INTERVAL raw -o - "$PLIST" 2>/dev/null || true)
    [ -z "$ORCH_CA" ] && ORCH_CA=$(plutil -extract EnvironmentVariables.DIYINFERENCE_ORCHESTRATOR_CA raw -o - "$PLIST" 2>/dev/null || true)
    [ -z "$ORCH_HTTP" ] && ORCH_HTTP=$(plutil -extract EnvironmentVariables.DIYINFERENCE_ORCHESTRATOR_ALLOW_HTTP raw -o - "$PLIST" 2>/dev/null || true)
    [ -z "$ORCH_COMMANDS" ] && ORCH_COMMANDS=$(plutil -extract EnvironmentVariables.DIYINFERENCE_ORCHESTRATOR_COMMANDS_ENDPOINT raw -o - "$PLIST" 2>/dev/null || true)
fi

cp -a "$REPO/diy_inference" "$DIR/"
cp -a "$REPO/tools" "$DIR/"
install -m 0644 "$REPO/pyproject.toml" "$DIR/"
install -m 0644 "$REPO/README.md" "$DIR/"

if [ ! -x "$DIR/.venv/bin/python" ]; then
    python3 -m venv "$DIR/.venv"
fi
"$DIR/.venv/bin/pip" install --disable-pip-version-check -e "$DIR"

CONVERT=""
RUN_JOB=""
if [ "$SKIP_CONVERTER" -eq 0 ]; then
    if [ ! -x "$DIR/export-venv/bin/python" ]; then
        python3 -m venv "$DIR/export-venv"
    fi
    "$DIR/export-venv/bin/pip" install --disable-pip-version-check \
        -r "$DIR/tools/model_export/requirements.txt"
    CONVERT="$DIR/export-venv/bin/python"
    RUN_JOB="$DIR/tools/model_export/run_job.py"
fi

sed -e "s|__PYTHON__|$DIR/.venv/bin/python|g" \
    -e "s|__MODEL__|$MODEL|g" \
    -e "s|__STATE__|$STATE|g" \
    -e "s|__BIND__|$BIND|g" \
    -e "s|__PORT__|$PORT|g" \
    -e "s|__TOKEN_FILE__|$TOKEN_FILE|g" \
    -e "s|__JOBS__|$STATE/convert-jobs|g" \
    -e "s|__LIBRARY__|$STATE/models|g" \
    -e "s|__CONVERT__|$CONVERT|g" \
    -e "s|__RUN_JOB__|$RUN_JOB|g" \
    -e "s|__DEVICE__|$DEVICE|g" \
    -e "s|__ACCEL__|$ACCEL|g" \
    -e "s|__THREADS__|$THREADS|g" \
    -e "s|__ORCH_ENDPOINT__|$ORCH_ENDPOINT|g" \
    -e "s|__ORCH_KEY__|$ORCH_KEY|g" \
    -e "s|__ORCH_CONTROL__|$ORCH_CONTROL|g" \
    -e "s|__ORCH_INTERVAL__|$ORCH_INTERVAL|g" \
    -e "s|__ORCH_CA__|$ORCH_CA|g" \
    -e "s|__ORCH_HTTP__|$ORCH_HTTP|g" \
    -e "s|__ORCH_COMMANDS__|$ORCH_COMMANDS|g" \
    "$HERE/com.hutchx86.diy-inference.plist" > "$PLIST"

wait_health() {
    HOST=$BIND
    [ "$BIND" = "0.0.0.0" ] && HOST=127.0.0.1
    [ "$BIND" = "::" ] && HOST="[::1]"
    [ "$BIND" = "::1" ] && HOST="[::1]"
    url="http://$HOST:$PORT/health"
    i=0
    while [ "$i" -lt 30 ]; do
        if "$DIR/.venv/bin/python" - "$url" <<'PY'
import json, sys, urllib.request
try:
    body = json.load(urllib.request.urlopen(sys.argv[1], timeout=1))
except Exception:
    raise SystemExit(1)
raise SystemExit(0 if body.get("ok") is True and body.get("service") == "diy-inference" and type(body.get("api")) is int and body.get("api") == 1 else 1)
PY
        then
            return 0
        fi
        i=$((i + 1))
        sleep 1
    done
    echo "install: service did not become healthy at $url" >&2
    return 1
}

if [ "$NO_START" -eq 0 ]; then
    launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    wait_health
fi
echo "installed $PLIST"
echo "endpoint http://$BIND:$PORT"
if [ -n "$TOKEN_FILE" ]; then
    echo "token file $TOKEN_FILE"
fi
