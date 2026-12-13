import ast
from typing import TYPE_CHECKING
from llvmlite import ir

from parse import expr
from parse.if_ import _body

if TYPE_CHECKING:
    from generator import GeneratorLLVM


# match subject:  -> C switch
#   case 1: / case 1 | 2:   -> 整型 case 值（可多值共享一个体）
#   case -1:                -> 负值常量
#   case _:  / case x:      -> default（位置即 C 的 default 位置）
#   case P as name:         -> 按 P 匹配，绑定名忽略
# 语义对齐 C：body 未遇 break/return 时向**源码序的下一个
# label** fallthrough；break 经 gen.breaks 栈跳出整个 switch；
# 无匹配且无 default -> 直接到 switch.end。

def visit(node: ast.Match, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    if gen.builder is None or not gen.in_func:
        raise ValueError('match/switch is only supported inside functions')
    b = gen.builder
    fn = b.function
    subj = expr.emit(node.subject, gen)
    if not isinstance(subj.type, ir.IntType):
        raise ValueError('switch subject must be an integer')
    sty = subj.type

    labels: list[tuple[list[int] | None, list[ast.stmt]]] = []
    for mc in node.cases:
        if mc.guard is not None:
            raise ValueError('match guards are not supported')
        labels.append((_pat_values(mc.pattern), mc.body))

    end_bb = fn.append_basic_block('switch.end')
    case_bbs = [fn.append_basic_block(f'switch.{i}')
                for i in range(len(labels))]
    default_bb = end_bb
    n_default = 0
    for (vals, _), bb in zip(labels, case_bbs):
        if vals is None:
            n_default += 1
            default_bb = bb
    if n_default > 1:
        raise ValueError('multiple default cases')

    # 派发：LLVM switch 指令；值按 subject 类型截断/符号化
    sw = b.switch(subj, default_bb)
    seen: set[int] = set()
    for (vals, _), bb in zip(labels, case_bbs):
        if vals is None:
            continue
        for v in vals:
            if v in seen:
                raise ValueError(f'duplicate case value: {v}')
            seen.add(v)
            sw.add_case(ir.Constant(sty, v & ((1 << sty.width) - 1)), bb)

    # 函数体按源码序排布：未终止的 body fallthrough 到下一 label
    gen.breaks.append(end_bb)
    for i, ((_, stmts), bb) in enumerate(zip(labels, case_bbs)):
        b.position_at_end(bb)
        _body(stmts, gen)
        if not b.block.is_terminated:
            nxt = case_bbs[i + 1] if i + 1 < len(case_bbs) else end_bb
            b.branch(nxt)
    gen.breaks.pop()
    b.position_at_end(end_bb)
    return gen


def _pat_values(p: ast.pattern) -> list[int] | None:
    # case 模式 -> 值列表；None 表示 default（_ / 捕获名 / as 绑定）
    if isinstance(p, ast.MatchValue):
        v = _const_int(p.value)
        if v is None:
            raise ValueError('case value must be an integer constant')
        return [v]
    if isinstance(p, ast.MatchOr):
        out: list[int] = []
        for sub in p.patterns:
            vs = _pat_values(sub)
            if vs is None:
                raise ValueError('wildcard inside or-pattern')
            out += vs
        return out
    if isinstance(p, ast.MatchAs):
        if p.pattern is None:
            return None           # case _ / case x：default
        return _pat_values(p.pattern)   # case 1 as y：忽略绑定
    raise ValueError(
        f'unsupported case pattern: {type(p).__name__}')


def _const_int(e: ast.expr) -> int | None:
    # 整型常量（含一元 +/-）；bool/float/str 拒绝
    if isinstance(e, ast.Constant) and isinstance(e.value, int) \
            and not isinstance(e.value, bool):
        return e.value
    if isinstance(e, ast.UnaryOp) \
            and isinstance(e.op, (ast.UAdd, ast.USub)):
        v = _const_int(e.operand)
        if v is not None:
            return v if isinstance(e.op, ast.UAdd) else -v
    return None
