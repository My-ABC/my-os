import ast
from typing import TYPE_CHECKING

from parse import expr

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def visit(node: ast.Expr, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    v = node.value
    if isinstance(v, ast.Call):
        expr.call(v, gen)  # 仅为副作用，丢弃返回值
        return gen
    raise ValueError(f'expression statements must be calls: {ast.dump(v)}')
