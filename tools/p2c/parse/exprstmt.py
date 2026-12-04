import ast
from typing import TYPE_CHECKING

from parse.expr import Expr

if TYPE_CHECKING:
    from generator import GeneratorC


def visit(node: ast.Expr, gen: 'GeneratorC') -> None:
    v: ast.expr = node.value
    if isinstance(v, ast.Constant) and v.value is Ellipsis:
        return                      # ... 占位体，跳过
    if isinstance(v, ast.Call):
        gen.writer.writeln(Expr.call_str(v, gen) + ';')
        return
    raise ValueError(f'unsupported expr statement: {ast.dump(v)}')
