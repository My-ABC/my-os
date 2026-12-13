from typing import Any

# p2l 类型标注。AST 转译器只按名字解析（见 parse/ctype.py）。
# 这里统一声明为 type = Any：让 Pylance 把 t.CXxx 当合法
# 类型表达式（含裸注解），不产生告警。
#
# 名字 -> C 类型对照：
#   CInt8/16/32/64   -> int8_t/16_t/32_t/64_t
#   CUInt8/16/32/64  -> uint8_t/16_t/32_t/64_t
#   CChar/CShort/CInt/CLong/CLongLong -> char/short/int/long/long long
#   CUChar/CUShort/CUInt/CULong/CULongLong -> 对应 unsigned
#   CFloat/CDouble   -> float/double
#   CPtr -> *（裸 t.CPtr = void*）；CArray -> []，CArrayN[N] -> [N]
#   CVoid -> void（仅返回注解）；t.CVoid | t.CPtr -> void*（LLVM i8*）
#   | 链顺序 = C 声明派生顺序，如 t.CInt8 | t.CPtr | t.CArrayN[10]
#   -> int8_t(*)[10]

type CInt8      = Any
type CInt16     = Any
type CInt32     = Any
type CInt64     = Any
type CUInt8     = Any
type CUInt16    = Any
type CUInt32    = Any
type CUInt64    = Any
type CChar      = Any
type CShort     = Any
type CInt       = Any
type CLong      = Any
type CLongLong  = Any
type CUChar     = Any
type CUShort    = Any
type CUInt      = Any
type CULong     = Any
type CULongLong = Any
type CFloat     = Any
type CDouble    = Any
# t.CPtr 裸用 = void*；t.CPtr[T] = 指向 T 的指针（等价 T | t.CPtr）
class CPtr[T]:
    pass
type CCharPtr   = Any          # char* 别名 = t.CChar | t.CPtr
type CArray     = Any
type CVoid      = Any          # 仅函数返回注解：-> t.CVoid 等价于省略


# t.CArrayN[N] -> [N]
class CArrayN[T]:
    pass


# t.CConst[T] 或 | 链内裸 t.CConst：const 限定词。
# 模块级全局 -> LLVM constant（.rodata）；参数/返回/局部变量忽略。
class CConst[T]:
    pass


TYPE_CHECKING = False   # if t.TYPE_CHECKING: ... -> 转译期跳过（类型检查专用）
