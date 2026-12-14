import ast
from typing import TYPE_CHECKING

from parse import ctype

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def visit(node: ast.AnnAssign, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    # c.Define -> 整型宏常量表
    if not isinstance(node.target, ast.Name):
        raise ValueError('define target must be a name')
    v = ctype.int_literal(node.value)
    if v is None:
        raise ValueError('c.Define only supports int constants')
    gen.macros[node.target.id] = v
    return gen
