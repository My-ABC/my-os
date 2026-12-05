from typing import Any

# p2l 宏/内建定义。AST 转译器按名字解析（parse/define_.py、
# parse/expr.py、parse/with_.py），值统一为 Any 让 Pylance
# 不把注解当非法类型表达式。

type Define = Any  # x: c.Define = expr -> #define x expr


def byref(x) -> Any:
    ...  # c.byref(x) -> &x（仅允许函数调用参数）


def getval(p) -> Any:
    ...  # c.getval(p) -> *p


def getadr(x) -> Any:
    ...  # c.getadr(x) -> &x


def setecho(on) -> Any:
    ...  # c.setecho(0/1) -> con_echo(on)：IO_READ 行回显开关（vim-like raw）


class scope:
    # with c.scope(): ... -> { ... }
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False
