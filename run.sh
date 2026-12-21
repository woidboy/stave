#!/bin/sh
# Run Stave from a checkout without installing it.
set -e
cd "$(dirname "$0")"
[ -d build ] || meson setup build
meson compile -C build
STAVE_LIBDIR="$PWD/build/src" PYTHONPATH="$PWD/src" exec python3 -m stave "$@"
