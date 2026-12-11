from typing import Any

# p2l 宏/内建定义。AST 转译器按名字解析（parse/define_.py、
# parse/expr.py、parse/with_.py），值统一为 Any 让 Pylance
# 不把注解当非法类型表达式。

type Define = Any  # x: c.Define = expr -> #define x expr


def Static(fn) -> Any:
    ...  # @c.Static -> internal linkage（不导出给其它模块）


def Extern(fn) -> Any:
    ...  # @c.Extern -> external linkage（默认，可省略）


def byref(x) -> Any:
    ...  # c.byref(x) -> &x（仅允许函数调用参数）


def getval(p) -> Any:
    ...  # c.getval(p) -> *p


def getadr(x) -> Any:
    ...  # c.getadr(x) -> &x


class scope:
    # with c.scope(): ... -> { ... }
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False
