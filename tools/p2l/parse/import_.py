import ast
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def visit(node: ast.Import, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    for a in node.names:
        gen.imports.add(a.asname or a.name)
    return gen
