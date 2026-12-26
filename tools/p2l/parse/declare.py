import ast
import sys
from typing import TYPE_CHECKING
from llvmlite import ir

from parse import ctype, expr

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def _elem_const(e, ty: ir.Type, gen):
    # 数组初始化元素 -> ir.Constant；e=None 表示补零元素
    if isinstance(ty, ir.ArrayType):
        if e is None:
            return ir.Constant(ty, None)   # zeroinitializer
        return _array_init(e, ty, gen)
    if e is None or (isinstance(e, ast.Constant) and e.value is None):
        # NULL / 缺省：指针 -> null，整数 -> 0，浮点 -> 0.0
        if isinstance(ty, ir.PointerType):
            return ir.Constant(ty, None)
        if isinstance(ty, ir.IntType):
            return ir.Constant(ty, 0)
        if isinstance(ty, (ir.FloatType, ir.DoubleType)):
            return ir.Constant(ty, 0.0)
        raise ValueError('cannot zero-init element of type %s' % ty)
    if isinstance(e, ast.UnaryOp) \
            and isinstance(e.op, (ast.USub, ast.UAdd)):
        v = _elem_const(e.operand, ty, gen)
        if isinstance(e.op, ast.UAdd):
            return v
        if isinstance(ty, ir.IntType):
            return ir.Constant(ty, -v.constant)
        if isinstance(ty, (ir.FloatType, ir.DoubleType)):
            return ir.Constant(ty, -float(v.constant))
        raise ValueError('bad unary op in array init')
    if isinstance(e, ast.Name) and gen is not None and e.id in gen.macros:
        e = ast.Constant(value=gen.macros[e.id])
    if isinstance(ty, ir.PointerType) \
            and isinstance(ty.pointee, ir.FunctionType):
        # 函数指针元素：函数名 -> ir.Function（常量初始化器）；
        # 签名必须完全一致（常量不能 bitcast）
        fn = expr.func_value(e, gen)
        if fn is not None:
            if fn.type == ty:
                return fn
            raise ValueError(
                'line %d: function pointer init signature mismatch'
                % e.lineno)
    if isinstance(e, ast.Constant):
        v = e.value
        if isinstance(v, bool) or (isinstance(v, int)
                                   and not isinstance(v, str)):
            if isinstance(ty, ir.IntType):
                return ir.Constant(ty, v)
            if isinstance(ty, (ir.FloatType, ir.DoubleType)):
                return ir.Constant(ty, float(v))
        elif isinstance(v, float):
            if isinstance(ty, (ir.FloatType, ir.DoubleType)):
                return ir.Constant(ty, v)
            if isinstance(ty, ir.IntType):
                return ir.Constant(ty, int(v))
        elif isinstance(v, str) and getattr(e, '_p2l_char', False) \
                and len(v) == 1:
            if isinstance(ty, ir.IntType):
                return ir.Constant(ty, ord(v))
    raise ValueError(
        'array init element must be a constant '
        '(int/float/char/NULL/nested list); '
        'pointer elements only accept NULL/0')


def _rep_count(e: ast.expr, gen) -> int:
    # [..] * N 的 N：整型常量（字面量/c.Define/一元/二元常量表达式）
    if isinstance(e, ast.Constant) and isinstance(e.value, int) \
            and not isinstance(e.value, bool):
        return e.value
    if isinstance(e, ast.Name) and gen is not None \
            and e.id in gen.macros:
        return _rep_count(ast.Constant(value=gen.macros[e.id]), gen)
    if isinstance(e, ast.UnaryOp) \
            and isinstance(e.op, (ast.UAdd, ast.USub)):
        v = _rep_count(e.operand, gen)
        return v if isinstance(e.op, ast.UAdd) else -v
    if isinstance(e, ast.BinOp):
        a, b = _rep_count(e.left, gen), _rep_count(e.right, gen)
        if isinstance(e.op, ast.Add):
            return a + b
        if isinstance(e.op, ast.Sub):
            return a - b
        if isinstance(e.op, ast.Mult):
            return a * b
        if isinstance(e.op, ast.FloorDiv):
            return a // b
        if isinstance(e.op, ast.Mod):
            return a % b
        if isinstance(e.op, ast.LShift):
            return a << b
        if isinstance(e.op, ast.RShift):
            return a >> b
        if isinstance(e.op, ast.BitOr):
            return a | b
        if isinstance(e.op, ast.BitAnd):
            return a & b
        if isinstance(e.op, ast.BitXor):
            return a ^ b
    raise ValueError(
        'line %d: array repeat count must be a constant int'
        % e.lineno)


def _init_elts(value: ast.expr, gen, depth: int = 0) -> list | None:
    # 初始化元素列表展开：[a, b] / [..] * N / n * [..] / x + y
    if depth > 8:
        return None
    if isinstance(value, ast.List):
        return list(value.elts)
    if isinstance(value, ast.BinOp):
        if isinstance(value.op, ast.Mult):
            if isinstance(value.left, ast.List):
                seq, cnt = value.left, value.right
            elif isinstance(value.right, ast.List):
                seq, cnt = value.right, value.left
            else:
                return None
            if len(seq.elts) != 1:
                raise ValueError(
                    'line %d: array repeat needs a single-element '
                    'list like [0] * N' % value.lineno)
            n = _rep_count(cnt, gen)
            if n < 0:
                raise ValueError(
                    'line %d: negative array repeat count %d'
                    % (value.lineno, n))
            sub = _init_elts(seq, gen, depth + 1)
            return (sub or []) * n if sub is not None else None
        if isinstance(value.op, ast.Add):
            a = _init_elts(value.left, gen, depth + 1)
            b = _init_elts(value.right, gen, depth + 1)
            if a is not None and b is not None:
                return a + b
    return None


def _array_init(value: ast.expr, ty: ir.Type,
                gen) -> ir.Value:
    # [e0, e1, ...] / (e0, ...) / [..] * N / 拼接 -> ArrayType 常量；不足补零
    if not isinstance(ty, ir.ArrayType):
        raise ValueError('array initializer needs an array type')
    elts = _init_elts(value, gen)
    if elts is None:
        raise ValueError(
            'line %d: array init must be a list literal [..], '
            '[..] * N or their concatenation' % value.lineno)
    if len(elts) > ty.count:
        raise ValueError(
            'line %d: array init has %d elements, type holds %d'
            % (value.lineno, len(elts), ty.count))
    vals = [_elem_const(e, ty.element, gen) for e in elts]
    vals += [_elem_const(None, ty.element, gen)
             for _ in range(ty.count - len(vals))]
    return ir.Constant(ty, vals)


def visit(node: ast.AnnAssign, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    ann, quals = ctype.split_quals(node.annotation)
    ty, sign = ctype.ir_type_sign(ann, gen)
    is_arr = isinstance(ty, ir.ArrayType)
    if isinstance(ty, ir.VoidType):
        raise ValueError('line %d: void variable' % node.lineno)
    if not isinstance(node.target, ast.Name):
        raise ValueError('declare target must be a name')
    name = node.target.id
    scope = gen.vars[-1]

    if name in scope:
        # 重复注解 -> 赋值；但 LLVM 类型必须一致，否则 alloca/global
        # 的元素类型与 store 的值类型不匹配，会产生非法 IR
        old_ty = gen.vtypes[-1].get(name)
        if old_ty is not None and str(old_ty) != str(ty):
            raise ValueError(
                f"line {node.lineno}: cannot redeclare '{name}' with "
                f"type {ty} (was {old_ty}); use a different name or "
                f"bare assignment for the old type")
        gen.signs[-1][name] = sign
        if node.value is not None:
            if is_arr:
                gen._store_name(name, _array_init(node.value, ty, gen))
            else:
                gen._store_name(name, expr.emit(node.value, gen))
        return gen

    # 内层作用域遮蔽外层同名变量：允许，但给 stderr 警告
    for outer in reversed(gen.vars[:-1]):
        if name in outer:
            print(f"[P2L Warning] Line {node.lineno}: Variable '{name}' "
                  f"shadows an outer variable. Use bare assignment "
                  f"'{name} = ...' to modify the outer one.",
                  file=sys.stderr)
            break

    if not gen.in_func:
        if quals - {'Static', 'Extern', 'Volatile', 'Const'}:
            raise ValueError('line %d: unsupported type qualifier'
                             % node.lineno)
        # 模块级 -> LLVM global（初始化必须是常量）；
        # 指针/数组全局默认 null/zeroinitializer。c.Static[T]
        # -> internal linkage（不导出，其它模块不可 import/限定访问）。
        init = (ir.Constant(ty, None)
                if isinstance(ty, (ir.PointerType, ir.ArrayType))
                else ir.Constant(ty, 0))
        if node.value is not None:
            if is_arr:
                init = _array_init(node.value, ty, gen)
            else:
                v = expr.emit(node.value, gen)
                if isinstance(ty, ir.PointerType) \
                        and isinstance(ty.pointee, ir.FunctionType):
                    # 函数指针全局：初值 = 签名一致的函数，或常量 0
                    if isinstance(v, ir.Function) and v.type == ty:
                        init = v
                    elif isinstance(v, ir.Constant) \
                            and isinstance(v.type, ir.IntType) \
                            and v.constant == 0:
                        init = ir.Constant(ty, None)
                    else:
                        raise ValueError(
                            'line %d: function pointer init needs a '
                            'function with matching signature or 0'
                            % node.lineno)
                elif not isinstance(v, ir.Constant):
                    raise ValueError('module-level init must be constant')
                elif isinstance(ty, ir.PointerType):
                    # 指针全局只能由常量 0（NULL）初始化
                    if isinstance(v.type, ir.IntType) and v.constant == 0:
                        init = ir.Constant(ty, None)
                    else:
                        raise ValueError(
                            'module-level pointer init must be constant 0')
                else:
                    init = gen.coerce(v, ty)
        g = ir.GlobalVariable(gen.module, ty, name)
        if gen.debug and gen._dbg is not None:
            gve = gen._dbg.global_expr(name)
            if gve is not None:
                g.set_metadata('dbg', gve)
        if 'Static' in quals:
            g.linkage = 'internal'
        if 'Volatile' in quals:
            gen.volatiles.add(g.name)
        if 'Const' in quals:
            g.global_constant = True   # @x = constant -> .rodata
            gen.consts[-1].add(name)
        g.initializer = init
        scope[name] = g
        gen.signs[-1][name] = sign
        gen.vtypes[-1][name] = ty
        gen.mark(g, sign)
        return gen

    # alloca 无 linkage 概念：c.Static/c.Extern 只允许模块级；
    # c.Volatile 两级皆可（访存指令加 volatile 标志）
    if quals & {'Static', 'Extern'}:
        raise ValueError('line %d: c.Static/c.Extern only at module level'
                         % node.lineno)

    # alloca 提升到函数入口块首条指令之前：循环体内的声明每次迭代
    # 只占一份栈空间（alloca-in-loop 在 -O0 下会持续消耗栈直至溢出）。
    entry = gen.builder.function.entry_basic_block
    cur = gen.builder.block
    if entry.instructions:
        gen.builder.position_before(entry.instructions[0])
    else:
        gen.builder.position_at_end(entry)
    alloca = gen.builder.alloca(ty, name=name)
    if 'Volatile' in quals:
        gen.volatiles.add(alloca.name)
    if 'Const' in quals:
        gen.consts[-1].add(name)
    gen.builder.position_at_end(cur)
    scope[name] = alloca
    gen.signs[-1][name] = sign
    gen.vtypes[-1][name] = ty
    gen.mark(alloca, sign)
    if gen.debug:
        gen._dbg.declare_var(alloca, name, ty, sign, node.lineno,
                             ctype.type_label(node.annotation))
    if node.value is not None:
        if is_arr:
            gen._store_name(name, _array_init(node.value, ty, gen))
        else:
            gen._store_name(name, expr.emit(node.value, gen))
    return gen
