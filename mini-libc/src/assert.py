# mini-libc assert：断言失败处理。
# 对标原 mini-libc/src/assert.c。
# C 版走 fprintf(stdout, ...) + abort()；p2l 无法取 extern 模块的
# 全局 stdout，printf 本就写 stdout，语义等价。
import t
import stdio   # type: ignore
import stdlib  # type: ignore


def __assert_fail(expr: t.CCharPtr, file: t.CCharPtr,
                  line: t.CUInt32, func: t.CCharPtr) -> t.CVoid:
    stdio.printf("Assertion failed: %s\n"
                 "  file: %s\n"
                 "  func: %s\n"
                 "  line: %u\n",
                 expr, file, func, line)
    stdlib.abort()
