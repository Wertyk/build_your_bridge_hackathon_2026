#!/bin/sh
# Fly mounts the volume owned by root; hand it to the app user, then drop privileges.
set -e
if [ "$(id -u)" = "0" ]; then
    mkdir -p /data
    chown countersign:countersign /data
    exec setpriv --reuid=countersign --regid=countersign --init-groups "$@"
fi
exec "$@"
