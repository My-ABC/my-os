import ast
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def visit(node: ast.With, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    # with c.scope(): ... -> IR 无块概念，直接透明访问函数体
    if len(node.items) != 1:
        raise ValueError('with: only single item supported')
    item = node.items[0]
    ctx = item.context_expr
    if item.optional_vars is not None or not (
            isinstance(ctx, ast.Call)
            and isinstance(ctx.func, ast.Attribute)
            and ctx.func.attr == 'scope'
            and isinstance(ctx.func.value, ast.Name)
            and ctx.func.value.id == 'c'
            and not ctx.args and not ctx.keywords):
        raise ValueError(f'unsupported with expr: {ast.dump(ctx)}')
    for stmt in node.body:
        gen._stmt(stmt)
    return gen
