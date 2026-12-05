import ast
from typing import TYPE_CHECKING
from llvmlite import ir

from parse.expr import emit

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def _bool(v: ir.Value, gen: 'GeneratorLLVM') -> ir.Value:
    # 条件归一化为 i1：比较/not 已是 i1；int 判 !=0；float 判 !=0.0
    assert gen.builder is not None
    if isinstance(v.type, ir.IntType):
        if v.type.width == 1:
            return v
        return gen.builder.icmp_signed('!=', v, ir.Constant(v.type, 0))
    return gen.builder.fcmp_ordered('!=', v, ir.Constant(v.type, 0.0))


def _body(stmts: list[ast.stmt], gen: 'GeneratorLLVM') -> None:
    gen.enter_scope()
    for stmt in stmts:
        gen._stmt(stmt)
    gen.leave_scope()


def visit(node: ast.If, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    if gen.builder is None or not gen.in_func:
        raise ValueError('if is only supported inside functions')
    fn = gen.builder.function
    cond = _bool(emit(node.test, gen), gen)

    then_bb = fn.append_basic_block('then')
    else_bb = fn.append_basic_block('else') if node.orelse else None
    end_bb = None  # 惰性创建：两分支都终止时不需要汇合块

    def merge() -> ir.Block:
        nonlocal end_bb
        if end_bb is None:
            end_bb = fn.append_basic_block('end')
        return end_bb

    gen.builder.cbranch(cond, then_bb, else_bb if else_bb else merge())

    gen.builder.position_at_end(then_bb)
    _body(node.body, gen)
    if not gen.builder.block.is_terminated:
        gen.builder.branch(merge())

    if else_bb is not None:
        gen.builder.position_at_end(else_bb)
        _body(node.orelse, gen)
        if not gen.builder.block.is_terminated:
            gen.builder.branch(merge())

    if end_bb is not None:
        gen.builder.position_at_end(end_bb)
    # end_bb 为 None：if/else 均终止，后续语句是死代码，builder 留在
    # 已终止块上（与 return 后写死代码的现状一致）
    return gen
