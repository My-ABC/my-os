import ast
from typing import TYPE_CHECKING

from parse.expr import Expr

if TYPE_CHECKING:
    from generator import GeneratorC


def visit(node: ast.AnnAssign, gen: 'GeneratorC') -> None:
    # xxx: c.Define = expr  ->  #define xxx expr
    # xxx: c.Define         ->  #define xxx
    ann = node.annotation
    if not (isinstance(ann, ast.Attribute) and ann.attr == 'Define'):
        raise ValueError(f'unsupported annotation: {ast.dump(ann)}')
    if not isinstance(node.target, ast.Name):
        raise ValueError('define target must be a name')

    value = ''
    if node.value is not None:
        value = ' ' + Expr.render(node.value, gen)
    gen.writer.writeln(f'#define {node.target.id}{value}')
