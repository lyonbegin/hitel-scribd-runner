#!/bin/sh
set -eu
mkdir -p /data /data/worker-journal /data/chrome-profile
chown hitel:hitel /data /data/worker-journal /data/chrome-profile
chmod 700 /data/worker-journal /data/chrome-profile
exec gosu hitel python -m runtime.supervisor
