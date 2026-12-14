import ast
from typing import TYPE_CHECKING
from llvmlite import ir

from parse import expr

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def _default_ret(gen: 'GeneratorLLVM'):
    # 非 void 函数隐式 return 0：指针返回 null（Constant(ptr,0)
    # 会打印成非法的 `ret i8* 0`），其余类型照旧 0。
    if isinstance(gen.ret_ty, ir.PointerType):
        return ir.Constant(gen.ret_ty, None)
    return ir.Constant(gen.ret_ty, 0)


def visit(node: ast.Return, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    assert gen.builder is not None
    if node.value is None:
        gen.builder.ret(None if gen.ret_void else _default_ret(gen))
    else:
        if gen.ret_void:
            raise ValueError('void function cannot return a value')
        v = gen.coerce(expr.emit(node.value, gen), gen.ret_ty)
        gen.builder.ret(v)
    return gen
