import ast
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def visit(node: ast.AnnAssign, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    # c.Define -> 整型宏常量表
    if not isinstance(node.target, ast.Name):
        raise ValueError('define target must be a name')
    if not (isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, int)):
        raise ValueError('c.Define only supports int constants')
    gen.macros[node.target.id] = node.value.value
    return gen
