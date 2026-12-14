#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# Create the host state tree and start the separate diy-inference Compose project.
set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ "$(id -u)" -eq 0 ]; then
    DEFAULT_STATE=/var/lib/diy-inference
else
    DEFAULT_STATE=${XDG_STATE_HOME:-$HOME/.local/state}/diy-inference
fi
STATE=${DIY_INFERENCE_STATE_DIR:-$DEFAULT_STATE}
PUBLISH=${DIY_INFERENCE_PUBLISH:-127.0.0.1}
PORT=${DIY_INFERENCE_PORT:-8090}
MODEL=${DIY_INFERENCE_MODEL:-}
FACE_MODELS=${DIY_INFERENCE_FACE_SOURCE:-}
DEVICE=${DIY_INFERENCE_DEVICE:-}

usage() {
    cat <<EOF
usage: install.sh [--state DIR] [--model PATH] [--face-models DIR] [--device NAME] [--publish ADDR] [--port PORT]
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --state) STATE=$2; shift 2 ;;
        --model) MODEL=$2; shift 2 ;;
        --face-models) FACE_MODELS=$2; shift 2 ;;
        --device) DEVICE=$2; shift 2 ;;
        --publish) PUBLISH=$2; shift 2 ;;
        --port) PORT=$2; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "install: unknown option $1" >&2; usage >&2; exit 2 ;;
    esac
done

command -v docker >/dev/null 2>&1 || { echo "install: docker is required" >&2; exit 2; }
install -d -m 0700 "$STATE" "$STATE/models" "$STATE/convert-jobs"
ENV_FILE=$STATE/env
if [ -z "$MODEL" ] && [ -f "$ENV_FILE" ]; then
    MODEL=$(sed -n 's/^DIY_INFERENCE_MODEL=//p' "$ENV_FILE" | tail -1)
fi
if [ -z "$DEVICE" ] && [ -f "$ENV_FILE" ]; then
    DEVICE=$(sed -n 's/^DIY_INFERENCE_DEVICE=//p' "$ENV_FILE" | tail -1)
fi
[ -n "$MODEL" ] || { echo "install: --model is required" >&2; exit 2; }

if [ ! -s "$STATE/token" ]; then
    umask 077
    if command -v openssl >/dev/null 2>&1; then
        openssl rand -hex 32 > "$STATE/token"
    else
        od -An -N32 -tx1 /dev/urandom | tr -d ' \n' > "$STATE/token"
    fi
fi
chmod 0600 "$STATE/token"

case "$MODEL" in
    /state/*) MODEL_IN_CONTAINER=$MODEL ;;
    *)
        [ -f "$MODEL" ] || { echo "install: model not found: $MODEL" >&2; exit 2; }
        SRC=$(CDPATH= cd -- "$(dirname -- "$MODEL")" && pwd)/$(basename "$MODEL")
        DEST=$STATE/models/$(basename "$MODEL")
        if [ ! "$SRC" -ef "$DEST" ]; then
            cp -L "$SRC" "$DEST"
        fi
        case "$SRC" in
            *.[rR][kK][nN][nN])
                TARGET=$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$SRC") || exit 2
                SIDE=$TARGET.json
                [ -f "$SIDE" ] || SIDE=$SRC.json
                [ -f "$SIDE" ] || { echo "install: RKNN sidecar missing: $SIDE" >&2; exit 2; }
                if [ ! "$SIDE" -ef "$DEST.json" ]; then cp -L "$SIDE" "$DEST.json"; fi
                ;;
        esac
        MODEL_IN_CONTAINER="/state/models/$(basename "$MODEL")"
        ;;
esac

if [ -n "$FACE_MODELS" ]; then
    [ -d "$FACE_MODELS" ] || { echo "install: face models dir not found: $FACE_MODELS" >&2; exit 2; }
    install -d -m 0700 "$STATE/models/face"
    for name in face_detection_yunet_2023mar.onnx face_recognition_sface_2021dec.onnx; do
        [ -f "$FACE_MODELS/$name" ] || { echo "install: missing $FACE_MODELS/$name" >&2; exit 2; }
        cp -L "$FACE_MODELS/$name" "$STATE/models/face/$name"
    done
fi
STATE_ABS=$(CDPATH= cd -- "$STATE" && pwd)
umask 077
ORCH_EXTRA=""
if [ -f "$ENV_FILE" ]; then
    ORCH_EXTRA=$(grep '^DIYINFERENCE_ORCHESTRATOR_' "$ENV_FILE" || true)
fi
cat > "$ENV_FILE" <<EOF
DIY_INFERENCE_STATE_DIR=$STATE_ABS
DIY_INFERENCE_PUBLISH=$PUBLISH
DIY_INFERENCE_PORT=$PORT
DIY_INFERENCE_MODEL=$MODEL_IN_CONTAINER
EOF
if [ -n "$DEVICE" ]; then
    printf 'DIY_INFERENCE_DEVICE=%s\n' "$DEVICE" >> "$ENV_FILE"
fi
if [ -n "$ORCH_EXTRA" ]; then
    printf '%s\n' "$ORCH_EXTRA" >> "$ENV_FILE"
fi
chmod 0600 "$ENV_FILE"

docker compose --env-file "$ENV_FILE" -f "$HERE/compose.yaml" up -d --build
HOST=$PUBLISH
[ "$PUBLISH" = "0.0.0.0" ] && HOST=127.0.0.1
i=0
while [ "$i" -lt 30 ]; do
    if docker compose --env-file "$ENV_FILE" -f "$HERE/compose.yaml" exec -T inference \
        python -c "import json,sys,urllib.request; b=json.load(urllib.request.urlopen('http://127.0.0.1:8090/health',timeout=1)); sys.exit(0 if b.get('ok') is True and b.get('service')=='diy-inference' and type(b.get('api')) is int and b.get('api')==1 else 1)" \
        >/dev/null 2>&1
    then
        break
    fi
    i=$((i + 1))
    sleep 1
done
if [ "$i" -ge 30 ]; then
    echo "install: service did not become healthy at http://$HOST:$PORT/health" >&2
    exit 1
fi
echo "endpoint http://$PUBLISH:$PORT"
echo "token file $STATE_ABS/token"
echo "environment $ENV_FILE"
