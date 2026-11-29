#!/bin/sh
# Run interactively over authenticated Fly SSH. VNC port is not published by fly.toml.
set -eu
export DISPLAY=:99
umask 077
pwfile=$(mktemp /tmp/hitel-vnc.XXXXXX)
trap 'rm -f "$pwfile"' EXIT HUP INT TERM
x11vnc -storepasswd "$pwfile"
# Private organization network only; connect using fly proxy on the local PC.
# No automatic sign-in, credential injection, or challenge bypass.
exec 3<&0
x11vnc -display :99 -rfbauth "$pwfile" -rfbport 5900 -once -timeout 600 -noshm -noxdamage -shared
