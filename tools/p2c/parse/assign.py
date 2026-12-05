import ast
from typing import TYPE_CHECKING

from parse.expr import Expr

if TYPE_CHECKING:
    from generator import GeneratorC


def visit(node: ast.Assign, gen: 'GeneratorC') -> None:
    # target = value
    # target: Name（须已声明）/ Subscript（ptr[i] = v）
    if len(node.targets) != 1:
        raise ValueError('multiple assign targets not supported yet')
    target = node.targets[0]
    value = Expr.render(node.value, gen)

    if isinstance(target, ast.Name):
        name = target.id
        if name not in gen.vars[-1]:
            raise ValueError(f'undeclared variable: {name}')
        gen.writer.writeln(f'{name} = {value};')
    elif isinstance(target, ast.Subscript):
        gen.writer.writeln(f'{Expr.subscript_str(target, gen)} = {value};')
    else:
        raise ValueError(f'unsupported assign target: {ast.dump(target)}')
