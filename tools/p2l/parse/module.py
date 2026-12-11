import ast
from typing import TYPE_CHECKING

from parse import functiondef

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def visit(node: ast.Module, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    functiondef.predeclare(node, gen)
    for stmt in node.body:
        gen._stmt(stmt)
    return gen
