import ast
import sys
from typing import TYPE_CHECKING
from llvmlite import ir

from parse.expr import emit
from parse.if_ import _body

if TYPE_CHECKING:
    from generator import GeneratorLLVM

I32 = ir.IntType(32)


def _range_bounds(node: ast.For, gen: 'GeneratorLLVM'):
    # for x in range(...) -> (lo, hi, step)，各实参只求值一次。
    # range(stop) / range(start, stop) / range(start, stop, step)
    it = node.iter
    if not (isinstance(it, ast.Call) and isinstance(it.func, ast.Name)
            and it.func.id == 'range' and not it.keywords):
        raise ValueError('for-in only supports range() for now')
    if not 1 <= len(it.args) <= 3:
        raise ValueError('range() takes 1 to 3 arguments')
    vals = [emit(a, gen) for a in it.args]
    if len(vals) == 1:
        return ir.Constant(I32, 0), vals[0], ir.Constant(I32, 1)
    if len(vals) == 2:
        return vals[0], vals[1], ir.Constant(I32, 1)
    return vals[0], vals[1], vals[2]


def visit(node: ast.For, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    if node.orelse:
        raise ValueError('for ... else not supported yet')
    if gen.builder is None or not gen.in_func:
        raise ValueError('for is only supported inside functions')
    if not isinstance(node.target, ast.Name):
        raise ValueError('for target must be a plain name')
    tname = node.target.id
    if tname in gen.for_targets:
        print(f"[P2L Warning] Line {node.lineno}: For target '{tname}' "
              f"reuses an enclosing for-loop variable; the inner loop "
              f"clobbers the outer counter.", file=sys.stderr)
    ptr = gen._lookup(tname)          # 循环变量必须先声明
    elem_ty = ptr.type.pointee
    if not isinstance(elem_ty, ir.IntType):
        raise ValueError('for target must be an integer variable')

    lo, hi, step = _range_bounds(node, gen)
    lo = gen.coerce(lo, elem_ty)
    hi = gen.coerce(hi, elem_ty)
    step = gen.coerce(step, elem_ty)

    fn = gen.builder.function
    cond_bb = fn.append_basic_block('for.cond')
    body_bb = fn.append_basic_block('for.body')
    incr_bb = fn.append_basic_block('for.incr')
    end_bb = fn.append_basic_block('for.end')

    # init: target = lo。lo/hi/step 是 SSA 值，定义于循环前驱块，
    # 对 cond/body/incr 各块均 dominate，无需 alloca。
    gen._store_name(tname, lo)
    step_pos = gen.builder.icmp_signed('>', step, ir.Constant(elem_ty, 0))

    gen.builder.branch(cond_bb)
    gen.builder.position_at_end(cond_bb)
    t = gen.builder.load(ptr)
    # step>0: i < hi；step<0: i > hi（step==0 走 > 分支，行为未定义）
    lt = gen.builder.icmp_signed('<', t, hi)
    gt = gen.builder.icmp_signed('>', t, hi)
    cont = gen.builder.select(step_pos, lt, gt)
    gen.builder.cbranch(cont, body_bb, end_bb)

    # continue -> incr（自增后再判条件），break -> end
    gen.loops.append((incr_bb, end_bb))
    gen.breaks.append(end_bb)
    gen.for_targets.append(tname)
    gen.builder.position_at_end(body_bb)
    _body(node.body, gen)
    gen.for_targets.pop()
    gen.loops.pop()
    gen.breaks.pop()
    if not gen.builder.block.is_terminated:
        gen.builder.branch(incr_bb)

    gen.builder.position_at_end(incr_bb)
    t = gen.builder.load(ptr)
    gen.builder.store(gen.builder.add(t, step), ptr)
    gen.builder.branch(cond_bb)

    gen.builder.position_at_end(end_bb)
    return gen
