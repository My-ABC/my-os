import ast
from typing import TYPE_CHECKING
from llvmlite import ir

from parse import ctype

if TYPE_CHECKING:
    from generator import GeneratorLLVM

I32 = ir.IntType(32)


def visit(node: ast.FunctionDef, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    a: ast.arguments = node.args
    if (a.posonlyargs or a.args or a.kwonlyargs
            or a.vararg or a.kwarg or a.defaults or a.kw_defaults):
        raise ValueError(f'{node.name}: parameters not supported yet')

    if node.returns is None:
        ret_ir = ir.VoidType()
        gen.ret_void = True
        gen.func_sign[node.name] = False
    else:
        ret_ir, ret_sign = ctype.ir_type_sign(node.returns)
        gen.ret_void = False
        gen.func_sign[node.name] = ret_sign
    gen.ret_ty = ret_ir if not gen.ret_void else I32

    fn = ir.Function(gen.module, ir.FunctionType(ret_ir, []), node.name)
    gen.funcs[node.name] = fn
    entry = fn.append_basic_block('entry')
    gen.builder = ir.IRBuilder(entry)
    gen.in_func = True
    gen.enter_scope()
    for stmt in node.body:
        gen._stmt(stmt)
    gen.leave_scope()
    gen.in_func = False
    if not entry.is_terminated:
        gen.builder.ret(None if gen.ret_void else ir.Constant(gen.ret_ty, 0))
    return gen
