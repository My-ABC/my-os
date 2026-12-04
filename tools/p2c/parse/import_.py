import ast
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from generator import GeneratorC


def visit(node: ast.Import, gen: 'GeneratorC') -> None:
    # import xxx：记录模块名（含 as 别名），供调用时剥前缀
    for a in node.names:
        gen.imports.add(a.asname or a.name)
