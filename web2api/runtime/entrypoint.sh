#!/bin/sh
set -eu
# X server socket directory must exist before dropping root privileges.
install -d -o root -g root -m 1777 /tmp/.X11-unix
mkdir -p /data /data/worker-journal /data/chrome-profile
chown hitel:hitel /data /data/worker-journal /data/chrome-profile
chmod 700 /data/worker-journal /data/chrome-profile
exec gosu hitel python -m runtime.supervisor
