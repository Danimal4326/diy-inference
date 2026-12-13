#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# Remove the diy-inference service. State and models stay unless --purge.
set -eu

CONF=${DIY_INFERENCE_CONF:-/etc/diy-inference}
STATE=${DIY_INFERENCE_STATE_DIR:-/var/lib/diy-inference}
DIR=${DIY_INFERENCE_DIR:-/opt/diy-inference}
PURGE=0

while [ $# -gt 0 ]; do
    case "$1" in
        --state) STATE=$2; shift 2 ;;
        --conf) CONF=$2; shift 2 ;;
        --dir) DIR=$2; shift 2 ;;
        --purge) PURGE=1; shift ;;
        -h|--help) echo "usage: uninstall.sh [--state DIR] [--conf DIR] [--dir DIR] [--purge]"; exit 0 ;;
        *) echo "uninstall: unknown option $1" >&2; exit 2 ;;
    esac
done

systemctl disable --now diy-inference.service 2>/dev/null || true
if systemctl is-active --quiet diy-inference.service; then
    echo "uninstall: diy-inference.service is still running" >&2
    exit 1
fi
rm -f /etc/systemd/system/diy-inference.service
systemctl daemon-reload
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
    P_CONF=$(safe_root "$CONF") || { echo "uninstall: refusing to purge $CONF" >&2; exit 2; }
    P_DIR=$(safe_root "$DIR") || { echo "uninstall: refusing to purge $DIR" >&2; exit 2; }
    rm -rf "$P_STATE" "$P_CONF" "$P_DIR"
    echo "removed service, state, configuration and code"
else
    echo "removed service; kept state at $STATE"
fi
