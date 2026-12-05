import ast
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from generator import GeneratorC


def visit(node: ast.With, gen: 'GeneratorC') -> None:
    # with c.scope(): ...  ->  { ... }
    if len(node.items) != 1:
        raise ValueError('with: only single item supported')
    item = node.items[0]
    ctx = item.context_expr
    if item.optional_vars is not None:
        raise ValueError('with: "as" target not supported')
    if not (isinstance(ctx, ast.Call)
            and isinstance(ctx.func, ast.Attribute)
            and ctx.func.attr == 'scope'
            and isinstance(ctx.func.value, ast.Name)
            and ctx.func.value.id == 'c'
            and not ctx.args and not ctx.keywords):
        raise ValueError(f'unsupported with expr: {ast.dump(ctx)}')

    gen.writer.writeln('{')
    gen.vars.append(set())  # C {} 块自带作用域
    with gen.writer.indent():
        for stmt in node.body:
            gen.stmt(stmt)
    gen.vars.pop()
    gen.writer.writeln('}')
