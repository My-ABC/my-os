import ast
from typing import TYPE_CHECKING
from llvmlite import ir

from parse import expr

if TYPE_CHECKING:
    from generator import GeneratorLLVM

# AugAssign 允许的操作；|= &= ^= //= 之外的算术/移位，位运算先不实现
_AUG_OK = {'Add', 'Sub', 'Mult', 'Div', 'Mod', 'LShift', 'RShift',
           'FloorDiv'}
_AUG_REJECT = {'BitOr', 'BitXor', 'BitAnd', 'MatMult', 'Pow'}


def _aug_target(node: ast.AugAssign, gen: 'GeneratorLLVM') -> ir.Value:
    # 返回左值指针与元素类型；Name 走符号表，Subscript 走 GEP
    assert gen.builder is not None
    if isinstance(node.target, ast.Name):
        return gen._lookup(node.target.id)
    if isinstance(node.target, ast.Subscript):
        return gen.lvalue_ptr(node.target)
    raise ValueError(f'unsupported augassign target: {ast.dump(node.target)}')


def visit_augassign(node: ast.AugAssign,
                    gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    name = type(node.op).__name__
    if name in _AUG_REJECT:
        raise ValueError(f'augassign {name} not supported yet')
    if name == 'FloorDiv':
        name = 'Div'
    if name not in _AUG_OK:
        raise ValueError(f'unsupported augassign: {name}')

    ptr = _aug_target(node, gen)
    elem_ty = ptr.type.pointee
    cur = gen.builder.load(ptr)
    # 复用表达式路径的符号标记：Name 用名字符号，Subscript 用指针符号
    if isinstance(node.target, ast.Name):
        gen.mark(cur, gen.name_sign(node.target.id))
    else:
        gen.mark(cur, gen.sign_of(ptr))
    rval = expr.emit(node.value, gen)
    res = expr._binop_vals(name, cur, rval, gen)
    gen.builder.store(gen.coerce(res, elem_ty), ptr)
    return gen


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
