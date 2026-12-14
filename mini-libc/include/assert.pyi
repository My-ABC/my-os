# p2l 存根：对标 mini-libc/include/assert.h。
# assert() 宏无法表达（函数式宏），p2l 侧用 assert_fail 手动等价：
#   if not cond: assert_fail("cond", __FILE__?, __LINE__?, "func")
# __FILE__/__LINE__/__func__ 无编译期等价物，调用方自行传字面量。
import t

def __assert_fail(expr: t.CCharPtr, file: t.CCharPtr,
                  line: t.CUInt32, func: t.CCharPtr) -> t.CVoid: ...
