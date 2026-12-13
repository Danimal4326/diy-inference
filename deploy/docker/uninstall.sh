#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# Stop and remove the diy-inference Compose project. State and models stay.
set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ "$(id -u)" -eq 0 ]; then
    DEFAULT_STATE=/var/lib/diy-inference
else
    DEFAULT_STATE=${XDG_STATE_HOME:-$HOME/.local/state}/diy-inference
fi
STATE=${DIY_INFERENCE_STATE_DIR:-$DEFAULT_STATE}
PURGE=0

while [ $# -gt 0 ]; do
    case "$1" in
        --state) STATE=$2; shift 2 ;;
        --purge) PURGE=1; shift ;;
        -h|--help) echo "usage: uninstall.sh [--state DIR] [--purge]"; exit 0 ;;
        *) echo "uninstall: unknown option $1" >&2; exit 2 ;;
    esac
done

ENV_FILE=$STATE/env
if [ -f "$ENV_FILE" ]; then
    docker compose --env-file "$ENV_FILE" -f "$HERE/compose.yaml" down
else
    docker compose -f "$HERE/compose.yaml" down
fi
safe_root() {
    [ -n "$1" ] || return 1
    case "$1" in /*) ;; *) return 1 ;; esac
    [ "$1" -ef / ] && return 1
    if [ -n "${HOME:-}" ] && [ "$1" -ef "$HOME" ]; then return 1; fi
    p=$(CDPATH= cd -- "$1" && pwd -P) || return 1
    [ "$p" -ef / ] && return 1
    if [ -n "${HOME:-}" ] && [ "$p" -ef "$HOME" ]; then return 1; fi
    case "$p" in /|/bin|/boot|/dev|/etc|/etc/ssl|/home|/lib|/lib64|/media|/mnt|/opt|/proc|/root|/run|/sbin|/srv|/sys|/tmp|/usr|/usr/local|/var|/var/lib|/Users|/Applications|/Library|/System|/Volumes|/private|/cores|/Network|/Developer) return 1 ;; esac
    printf '%s\n' "$p"
}

if [ "$PURGE" -eq 1 ]; then
    P_STATE=$(safe_root "$STATE") || { echo "uninstall: refusing to purge $STATE" >&2; exit 2; }
    rm -rf "$P_STATE"
    echo "removed $P_STATE"
else
    echo "kept state at $STATE"
fi
