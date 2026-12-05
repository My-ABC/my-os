import ast
from typing import TYPE_CHECKING
from llvmlite import ir

from parse import expr

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def visit(node: ast.Return, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    assert gen.builder is not None
    if node.value is None:
        gen.builder.ret(None if gen.ret_void else ir.Constant(gen.ret_ty, 0))
    else:
        if gen.ret_void:
            raise ValueError('void function cannot return a value')
        v = gen.coerce(expr.emit(node.value, gen), gen.ret_ty)
        gen.builder.ret(v)
    return gen
