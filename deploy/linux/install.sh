#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# Install or update diy-inference on a Linux host. Idempotent; it never removes
# models, jobs or the service's state.
set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO=$(CDPATH= cd -- "$HERE/../.." && pwd)
DIR=${DIY_INFERENCE_DIR:-/opt/diy-inference}
CONF=${DIY_INFERENCE_CONF:-/etc/diy-inference}
STATE=${DIY_INFERENCE_STATE_DIR:-/var/lib/diy-inference}
BIND=${DIY_INFERENCE_BIND:-127.0.0.1}
PORT=${DIY_INFERENCE_PORT:-8090}
MODEL=${DIY_INFERENCE_MODEL:-}
FACE_MODELS=${DIY_INFERENCE_FACE_SOURCE:-}
TOKEN=${DIY_INFERENCE_TOKEN:-}
DEVICE=${DIY_INFERENCE_DEVICE:-}
NO_START=0
SKIP_CONVERTER=0

usage() {
    cat <<EOF
usage: install.sh --model PATH [--face-models DIR] [--bind ADDR] [--port PORT]
                  [--token VALUE] [--device NAME] [--no-start] [--skip-converter]

A non-loopback bind gets a generated token when --token is omitted. The token
is written to $CONF/token mode 0600.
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

[ "$(id -u)" -eq 0 ] || { echo "install: run as root" >&2; exit 2; }
[ -n "$MODEL" ] || { echo "install: --model or DIY_INFERENCE_MODEL is required" >&2; exit 2; }

install -d -m 0755 "$DIR" "$CONF"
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
TOKEN_FILE=""
if [ "$TOKEN_REQUIRED" -eq 1 ]; then
    TOKEN_FILE=$CONF/token
    if [ -n "$TOKEN" ]; then
        printf '%s\n' "$TOKEN" > "$TOKEN_FILE"
    elif [ ! -s "$TOKEN_FILE" ]; then
        if command -v openssl >/dev/null 2>&1; then
            openssl rand -hex 32 > "$TOKEN_FILE"
        else
            od -An -N32 -tx1 /dev/urandom | tr -d ' \n' > "$TOKEN_FILE"
        fi
    fi
    chmod 0600 "$TOKEN_FILE"
else
    TOKEN=""
fi

if [ -z "$DEVICE" ] && [ -f "$CONF/env" ]; then
    DEVICE=$(sed -n 's/^DIY_INFERENCE_DEVICE=//p' "$CONF/env" | tail -1)
fi
EXTRA=""
if [ -f "$CONF/env" ]; then
    EXTRA=$(grep -E '^(DIY_INFERENCE_(ACCEL|THREADS|UI_HOSTS)=|DIYINFERENCE_ORCHESTRATOR_|DIY_ORCHESTRATOR_)' "$CONF/env" || true)
fi

cp -a "$REPO/diy_inference" "$DIR/"
cp -a "$REPO/tools" "$DIR/"
install -m 0644 "$REPO/pyproject.toml" "$DIR/"
install -m 0644 "$REPO/README.md" "$DIR/"

if [ ! -x "$DIR/.venv/bin/python" ]; then
    python3 -m venv "$DIR/.venv"
fi
"$DIR/.venv/bin/pip" install --disable-pip-version-check -e "$DIR"

if [ "$SKIP_CONVERTER" -eq 0 ]; then
    if [ ! -x "$DIR/export-venv/bin/python" ]; then
        python3 -m venv "$DIR/export-venv"
    fi
    "$DIR/export-venv/bin/pip" install --disable-pip-version-check \
        -r "$DIR/tools/model_export/requirements.txt"
fi
chown -R root:root "$DIR"
chmod -R go-w "$DIR"

{
    printf 'DIY_INFERENCE_MODEL=%s\n' "$MODEL"
    printf 'DIY_INFERENCE_BIND=%s\n' "$BIND"
    printf 'DIY_INFERENCE_PORT=%s\n' "$PORT"
    printf 'DIY_INFERENCE_STATE_DIR=%s\n' "$STATE"
    printf 'DIY_INFERENCE_MODEL_LIBRARY=%s\n' "$STATE/models"
    printf 'DIY_INFERENCE_CONVERT_JOBS=%s\n' "$STATE/convert-jobs"
    if [ -n "$DEVICE" ]; then
        printf 'DIY_INFERENCE_DEVICE=%s\n' "$DEVICE"
    fi
    if [ -n "$TOKEN_FILE" ]; then
        printf 'DIY_INFERENCE_TOKEN_FILE=%s\n' "$TOKEN_FILE"
    fi
    if [ "$SKIP_CONVERTER" -eq 0 ]; then
        printf 'DIY_INFERENCE_CONVERT_PYTHON=%s\n' "$DIR/export-venv/bin/python"
        printf 'DIY_INFERENCE_RUN_JOB=%s\n' "$DIR/tools/model_export/run_job.py"
    fi
    if [ -n "$EXTRA" ]; then
        printf '%s\n' "$EXTRA"
    fi
    for name in ENDPOINT KEY CONTROL_KEY INTERVAL CA ALLOW_HTTP COMMANDS_ENDPOINT; do
        eval "value=\${DIYINFERENCE_ORCHESTRATOR_$name:-}"
        if [ -n "$value" ]; then
            printf 'DIYINFERENCE_ORCHESTRATOR_%s=%s\n' "$name" "$value"
        fi
    done
} > "$CONF/env"
chmod 0600 "$CONF/env"

sed -e "s|__DIR__|$DIR|g" -e "s|__CONF__|$CONF|g" \
    "$HERE/diy-inference.service" > /etc/systemd/system/diy-inference.service
systemctl daemon-reload
systemctl enable diy-inference.service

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
    systemctl restart diy-inference.service
    wait_health
    systemctl --no-pager --full status diy-inference.service
else
    echo "installed; service not started (--no-start)"
fi
echo "endpoint http://$BIND:$PORT"
if [ -n "$TOKEN_FILE" ]; then
    echo "token file $TOKEN_FILE"
fi
