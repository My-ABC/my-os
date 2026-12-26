from typing import Any

import t

# p2l 宏/内建定义。AST 转译器按名字解析（parse/define_.py、
# parse/expr.py、parse/with_.py），值统一为 Any 让 Pylance
# 不把注解当非法类型表达式。

type Define = Any  # x: c.Define = expr -> #define x expr


class Static:
    # 双用：@c.Static 装饰器（函数 internal linkage）/
    #       c.Static[T] 注解（模块级全局 internal linkage）
    def __init__(self, fn: Any = None) -> None: ...

    def __call__(self, *args: Any, **kwargs: Any) -> Any: ...

    @classmethod
    def __class_getitem__(cls, item: Any) -> Any: ...


class Extern:
    # 同上；external 是默认，c.Extern[T] 只是显式写法
    def __init__(self, fn: Any = None) -> None: ...

    def __call__(self, *args: Any, **kwargs: Any) -> Any: ...

    @classmethod
    def __class_getitem__(cls, item: Any) -> Any: ...


class Volatile:
    # c.Volatile[T] 或 | 链内裸 c.Volatile：访存加 volatile 标志。
    # 仅作用于直接变量访问；经指针间接访问不携带。
    def __init__(self, fn: Any = None) -> None: ...

    def __call__(self, *args: Any, **kwargs: Any) -> Any: ...

    @classmethod
    def __class_getitem__(cls, item: Any) -> Any: ...


class Const:
    # c.Const[T] 或 | 链内裸 c.Const：const 限定词。
    # 模块级全局 -> LLVM constant（.rodata）；参数/返回/局部忽略。
    @classmethod
    def __class_getitem__(cls, item: Any) -> Any: ...


class cast:
    # c.cast[T](x) -> (T)x 显式转换；T 用 t.CXxx | t.CPtr 链
    @classmethod
    def __class_getitem__(cls, item: Any) -> Any: ...


def byref(x) -> Any:
    ...  # c.byref(x) -> &x（仅允许函数调用参数）


def getval(p) -> Any:
    ...  # c.getval(p) -> *p


def getadr(x) -> Any:
    ...  # c.getadr(x) -> &x


def sizeof(x: Any) -> t.CUInt32:
    ...  # c.sizeof(T)/c.sizeof(var) -> 编译期 i32 常量（字节数）


def left_add(x) -> Any:
    ...  # c.left_add(x) -> ++x（前缀自增，返回新值）


def right_add(x) -> Any:
    ...  # c.right_add(x) -> x++（后缀自增，返回旧值）


def left_sub(x) -> Any:
    ...  # c.left_sub(x) -> --x（前缀自减，返回新值）


def right_sub(x) -> Any:
    ...  # c.right_sub(x) -> x--（后缀自减，返回旧值）


class scope:
    # with c.scope(): ... -> { ... }
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class For:
    # with c.For(cond, incr): ... -> C for 的 cond/incr 段
    # （init 写在 with 前的普通赋值；incr 用 c.right_add(i) 等表达式）
    def __init__(self, *args: Any) -> None: ...

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False
