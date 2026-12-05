import ast
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def visit(node: ast.Module, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    for stmt in node.body:
        gen._stmt(stmt)
    return gen
