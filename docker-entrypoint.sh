#!/bin/sh
set -e

UMASK_VAL="${UMASK:-002}"
umask "$UMASK_VAL"
export HOME="${HOME:-/config}"

# Case 1: Drop privileges to PUID:PGID when started as root and requested via env
if [ "$(id -u)" = "0" ] && { [ -n "${PUID:-}" ] || [ -n "${PGID:-}" ]; }; then
    TARGET_UID="${PUID:-1000}"
    TARGET_GID="${PGID:-1000}"

    if ! getent group "$TARGET_GID" >/dev/null 2>&1; then
        groupadd -g "$TARGET_GID" movarr 2>/dev/null || true
    fi
    if ! getent passwd "$TARGET_UID" >/dev/null 2>&1; then
        useradd -u "$TARGET_UID" -g "$TARGET_GID" -d /config -M -s /usr/sbin/nologin movarr 2>/dev/null || true
    fi

    # Only chown /config and /opt/venv when ownership differs (never touch /data media volumes)
    mkdir -p /config
    if [ "$(stat -c '%u:%g' /config)" != "$TARGET_UID:$TARGET_GID" ]; then
        chown -R "$TARGET_UID:$TARGET_GID" /config
    fi
    if [ -d /opt/venv ] && [ "$(stat -c '%u:%g' /opt/venv)" != "$TARGET_UID:$TARGET_GID" ]; then
        chown -R "$TARGET_UID:$TARGET_GID" /opt/venv
    fi

    exec gosu "$TARGET_UID:$TARGET_GID" "$@"
fi

# Case 2: Already non-root or PUID/PGID not set
exec "$@"
