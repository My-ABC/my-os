import ast
from typing import TYPE_CHECKING

from parse.ctype import c_type

if TYPE_CHECKING:
    from generator import GeneratorC


def visit(node: ast.FunctionDef, gen: 'GeneratorC') -> None:
    a: ast.arguments = node.args
    if (a.posonlyargs or a.args or a.kwonlyargs
            or a.vararg or a.kwarg or a.defaults or a.kw_defaults):
        raise ValueError(f'{node.name}: parameters not supported yet')

    ret: str = c_type(node.returns)
    gen.writer.writeln(f'{ret} {node.name}(void) {{')
    with gen.writer.indent():
        for stmt in node.body:
            gen.visit(stmt)
    gen.writer.writeln('}')
