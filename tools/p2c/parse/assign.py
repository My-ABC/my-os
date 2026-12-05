import ast
from typing import TYPE_CHECKING
from llvmlite import ir

from parse import expr

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def visit(node: ast.Assign, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    if len(node.targets) != 1:
        raise ValueError('multiple assign targets not supported yet')
    target = node.targets[0]
    val = expr.emit(node.value, gen)
    if isinstance(target, ast.Name):
        gen._store_name(target.id, val)
    elif isinstance(target, ast.Subscript):
        ptr = gen.lvalue_ptr(target)
        elem_ty = ptr.type.pointee
        gen.builder.store(gen.coerce(val, elem_ty), ptr)
    else:
        raise ValueError(f'unsupported assign target: {ast.dump(target)}')
    return gen
