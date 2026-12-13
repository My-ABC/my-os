import ast
from typing import TYPE_CHECKING
from llvmlite import ir

from parse.expr import emit, to_bool

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def _body(stmts: list[ast.stmt], gen: 'GeneratorLLVM') -> None:
    # 块的词法位置取首条语句（DWARF 行号本就语句级粒度）
    first = stmts[0] if stmts else None
    gen.enter_scope(
        line=getattr(first, 'lineno', 0),
        col=getattr(first, 'col_offset', -1) + 1)
    for stmt in stmts:
        gen._stmt(stmt)
    gen.leave_scope()


def _is_type_checking(test: ast.expr) -> bool:
    # TYPE_CHECKING / t.TYPE_CHECKING / typing.TYPE_CHECKING：
    # 转译期恒 False（仅类型检查器视为真）
    if isinstance(test, ast.Name):
        return test.id == 'TYPE_CHECKING'
    return (isinstance(test, ast.Attribute)
            and test.attr == 'TYPE_CHECKING'
            and isinstance(test.value, ast.Name)
            and test.value.id in ('t', 'typing'))


def visit(node: ast.If, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    if _is_type_checking(node.test):
        # if 体是类型检查专用，转译期跳过；else 体恒执行。
        # 模块级 else 不加作用域（顶层本就无块作用域），
        # 函数内与普通 if 分支一致走 _body。
        if node.orelse:
            if gen.in_func:
                _body(node.orelse, gen)
            else:
                for stmt in node.orelse:
                    gen._stmt(stmt)
        return gen
    if gen.builder is None or not gen.in_func:
        raise ValueError('if is only supported inside functions')
    fn = gen.builder.function
    cond = to_bool(emit(node.test, gen), gen)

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
