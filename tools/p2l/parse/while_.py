import ast
from typing import TYPE_CHECKING
from llvmlite import ir

from parse.expr import emit, to_bool
from parse.if_ import _body

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def visit(node: ast.While, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    if node.orelse:
        raise ValueError('while ... else not supported yet')
    if gen.builder is None or not gen.in_func:
        raise ValueError('while is only supported inside functions')
    fn = gen.builder.function
    cond_bb = fn.append_basic_block('while.cond')
    body_bb = fn.append_basic_block('while.body')
    end_bb = fn.append_basic_block('while.end')

    gen.builder.branch(cond_bb)
    gen.builder.position_at_end(cond_bb)
    cond = to_bool(emit(node.test, gen), gen)
    gen.builder.cbranch(cond, body_bb, end_bb)

    # 循环上下文：continue 回条件块，break 去结束块
    gen.loops.append((cond_bb, end_bb))
    gen.breaks.append(end_bb)
    gen.builder.position_at_end(body_bb)
    _body(node.body, gen)
    gen.loops.pop()
    gen.breaks.pop()
    if not gen.builder.block.is_terminated:
        gen.builder.branch(cond_bb)
    gen.builder.position_at_end(end_bb)
    return gen


def visit_break(node: ast.Break, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    assert gen.builder is not None
    if not gen.breaks:
        raise ValueError('break outside loop/switch')
    gen.builder.branch(gen.breaks[-1])
    return gen


def visit_continue(node: ast.Continue, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    assert gen.builder is not None
    if not gen.loops:
        raise ValueError('continue outside loop')
    gen.builder.branch(gen.loops[-1][0])
    return gen
