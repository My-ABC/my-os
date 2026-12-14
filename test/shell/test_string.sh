#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
BUILD_DIR=$(mktemp -d)
trap 'rm -rf "$BUILD_DIR"' EXIT HUP INT TERM

# src/lib/string.c 已迁移 p2l -> src/lib/string.py；此处编译
# oldc.tar.gz 归档的 C 参考实现做单元测试（.py 由 QEMU 集成测试覆盖）
tar -xzf "$ROOT/oldc.tar.gz" -C "$BUILD_DIR"
sh "$ROOT/test/support/compile_c_test" "$ROOT/test/c/test_string.c" \
    "$BUILD_DIR/oldc/src/lib/string.c"
