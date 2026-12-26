from typing import Any

import t

# p2l 编译器魔法库（builtin namespace）。
# parse 层按名字直翻 LLVM IR / 内建序列，这里的 def 只是
# Pylance/类型检查用的存根，不产生 IR。
# 各小节按需扩展；当前仅 va（变参）一组。

# ---- va：变参（va_list）----
#
# 目标 ABI：i386 cdecl，所有实参走栈。
# va_list = i8* 变参游标（llvm.va_start/va_end intrinsic 初始化/
# 复位，va_arg 手工 GEP 推进）。va_start 的第二参 last 在 i386
# 上被忽略（无寄存器参数区），仅为对齐 C 语法保留。
# va_list 按值传递 = 传游标本身；va_copy 拷贝游标值。

va_list = t.CPtr   # 注解别名：builtin.va_list -> i8*


def va_start(ap: va_list, last: Any) -> t.CVoid: ...


def va_arg(ap: va_list, ty: Any = None) -> Any:
    # 两种等价写法（parse 层都识别）：
    #   builtin.va_arg(ap, t.CInt32)      # 第二参是类型名
    #   builtin.va_arg[t.CInt32](ap)      # subscript 形态
    ...


def va_end(ap: va_list) -> t.CVoid: ...


def va_copy(dst: va_list, src: va_list) -> t.CVoid: ...
