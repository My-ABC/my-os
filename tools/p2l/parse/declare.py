import ast
from typing import TYPE_CHECKING
from llvmlite import ir

from parse import ctype, expr

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def visit(node: ast.AnnAssign, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    ty, sign = ctype.ir_type_sign(node.annotation)
    if not isinstance(node.target, ast.Name):
        raise ValueError('declare target must be a name')
    name = node.target.id
    scope = gen.vars[-1]

    if name in scope:
        # 重复注解 -> 赋值
        gen.signs[-1][name] = sign
        if node.value is not None:
            gen._store_name(name, expr.emit(node.value, gen))
        return gen

    if not gen.in_func:
        # 模块级 -> LLVM global（初始化必须是常量）
        init = ir.Constant(ty, 0)
        if node.value is not None:
            v = expr.emit(node.value, gen)
            if not isinstance(v, ir.Constant):
                raise ValueError('module-level init must be constant')
            init = gen.coerce(v, ty)
        g = ir.GlobalVariable(gen.module, ty, name)
        g.initializer = init
        scope[name] = g
        gen.signs[-1][name] = sign
        gen.mark(g, sign)
        return gen

    alloca = gen.builder.alloca(ty, name=name)
    scope[name] = alloca
    gen.signs[-1][name] = sign
    gen.mark(alloca, sign)
    if node.value is not None:
        gen._store_name(name, expr.emit(node.value, gen))
    return gen
