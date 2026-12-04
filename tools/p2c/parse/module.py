import ast
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from generator import GeneratorC

# p2c 内部模块：类型标注(t)与宏定义(c)，不产生 #include
P2C_MODULES = {'t', 'c'}


def visit(node: ast.Module, gen: 'GeneratorC') -> None:
    # 预扫顶层 import：#include 必须在文件头，先于一切代码输出
    for stmt in node.body:
        if isinstance(stmt, ast.Import):
            for a in stmt.names:
                name = a.asname or a.name
                if name not in P2C_MODULES:
                    gen.writer.writeln(f'#include <{name}.h>')
    for stmt in node.body:
        gen.stmt(stmt)
