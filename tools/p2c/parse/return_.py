import ast
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from generator import GeneratorC


def visit(node: ast.Return, gen: 'GeneratorC') -> None:
    if node.value is None:
        gen.writer.writeln('return;')
    else:
        from parse.expr import Expr
        gen.writer.writeln(f'return {Expr.render(node.value, gen)};')
