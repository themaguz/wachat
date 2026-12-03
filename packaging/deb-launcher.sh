#!/bin/sh
# Peluncur sistem untuk instalasi .deb.
set -eu
export GSK_RENDERER="${GSK_RENDERER:-gl}"
exec /usr/bin/python3 -s /usr/lib/wachat/launch.py "$@"