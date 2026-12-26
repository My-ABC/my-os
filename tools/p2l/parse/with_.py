import ast
from typing import TYPE_CHECKING

from parse import for_, label
from parse.if_ import _body

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def visit(node: ast.With, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    # with c.scope(): ... -> IR 无块概念，直接透明访问函数体
    if len(node.items) != 1:
        raise ValueError('with: only single item supported')
    item = node.items[0]
    ctx = item.context_expr
    if item.optional_vars is None \
            and label.setlabel_call(ctx) is not None:
        # with c.Setlabel("x"): ... -> 定义标签 x，块体带作用域
        label.define(label.label_name(ctx), gen)
        _body(node.body, gen)
        return gen
    if item.optional_vars is None \
            and isinstance(ctx, ast.Call) \
            and isinstance(ctx.func, ast.Attribute) \
            and ctx.func.attr == 'For' \
            and isinstance(ctx.func.value, ast.Name) \
            and ctx.func.value.id == 'c':
        # with c.For(cond, incr): ... -> C for 的 cond/incr 段
        for_.cfor(ctx, node.body, gen)
        return gen
    if item.optional_vars is not None or not (
            isinstance(ctx, ast.Call)
            and isinstance(ctx.func, ast.Attribute)
            and ctx.func.attr == 'scope'
            and isinstance(ctx.func.value, ast.Name)
            and ctx.func.value.id == 'c'
            and not ctx.args and not ctx.keywords):
        raise ValueError(f'unsupported with expr: {ast.dump(ctx)}')
    # IR 无块概念（透明），但编译期仍要建作用域：
    # 体内声明不泄漏到外层，与 if/for 分支语义一致。
    _body(node.body, gen)
    return gen
