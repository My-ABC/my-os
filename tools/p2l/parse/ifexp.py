import ast
from typing import TYPE_CHECKING
from llvmlite import ir

from parse.expr import emit, to_bool, _common_ty

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def visit(node: ast.IfExp, gen: 'GeneratorLLVM') -> ir.Value:
    # a if cond else b：两臂可能有副作用，必须分支求值 + phi 汇合，
    # 不能用 select（select 会无条件求值两臂）。
    if gen.builder is None or not gen.in_func:
        raise ValueError('if-expression is only supported inside functions')
    assert gen.builder is not None
    fn = gen.builder.function

    cond = to_bool(emit(node.test, gen), gen)
    then_bb = fn.append_basic_block('ifexp.then')
    else_bb = fn.append_basic_block('ifexp.else')
    merge_bb = fn.append_basic_block('ifexp.end')

    gen.builder.cbranch(cond, then_bb, else_bb)

    gen.builder.position_at_end(then_bb)
    v_then = emit(node.body, gen)
    # 嵌套 ifexp 等会把求值终点移到别的块：记录实际末块作为
    # coerce/branch 与 phi 前驱
    then_end = gen.builder.block

    gen.builder.position_at_end(else_bb)
    v_else = emit(node.orelse, gen)
    else_end = gen.builder.block

    ty = _common_ty(v_then.type, v_else.type)
    sign = gen.sign_of(v_then) or gen.sign_of(v_else)

    gen.builder.position_at_end(then_end)
    vt = gen.coerce(v_then, ty)
    gen.builder.branch(merge_bb)

    gen.builder.position_at_end(else_end)
    ve = gen.coerce(v_else, ty)
    gen.builder.branch(merge_bb)

    gen.builder.position_at_end(merge_bb)
    phi = gen.builder.phi(ty)
    phi.add_incoming(vt, then_end)
    phi.add_incoming(ve, else_end)
    gen.mark(phi, sign)
    return phi
