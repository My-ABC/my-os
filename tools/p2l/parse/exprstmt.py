import ast
from typing import TYPE_CHECKING

from parse import expr, label

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def visit(node: ast.Expr, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    v = node.value
    if label.setlabel_call(v) is not None:
        return label.visit_stmt(node, gen)   # c.Setlabel("x") 标签定义
    if isinstance(v, ast.Call):
        expr.call(v, gen)  # 仅为副作用，丢弃返回值
        return gen
    raise ValueError(f'expression statements must be calls: {ast.dump(v)}')
