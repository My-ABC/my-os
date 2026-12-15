#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
OLDC_TMP=$(mktemp -d)
trap 'rm -rf "$OLDC_TMP"' EXIT HUP INT TERM
tar -xzf "$ROOT/oldc.tar.gz" -C "$OLDC_TMP"
sh "$ROOT/test/support/compile_c_test" "$ROOT/test/c/test_device_drivers.c" \
    "$ROOT/src/drivers/keyboard.c" "$OLDC_TMP/oldc/drivers/pic.c" \
    "$OLDC_TMP/oldc/drivers/pit.c" "$OLDC_TMP/oldc/src/drivers/serial.c"
