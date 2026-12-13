import ast
from typing import TYPE_CHECKING

from parse import dbg, functiondef

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def visit(node: ast.Module, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    if gen.debug and gen._dbg is None:
        gen._dbg = dbg.DebugInfo(gen)
        gen._dbg.begin_module(node)
    functiondef.predeclare(node, gen)
    for stmt in node.body:
        gen._stmt(stmt)
    return gen
