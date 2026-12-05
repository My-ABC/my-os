import ast
from typing import TYPE_CHECKING
from llvmlite import ir

if TYPE_CHECKING:
    from generator import GeneratorLLVM

I32 = ir.IntType(32)
I8 = ir.IntType(8)

BINOPS = {'Add': 'add', 'Sub': 'sub', 'Mult': 'mul',
          'Div': 'sdiv', 'Mod': 'srem',
          'LShift': 'shl', 'RShift': 'ashr',
          'BitAnd': 'and_', 'BitOr': 'or_', 'BitXor': 'xor'}
FCMP = {'Lt': '<', 'LtE': '<=', 'Gt': '>', 'GtE': '>=',
        'Eq': '==', 'NotEq': '!='}
ICMP = {'Lt': '<', 'LtE': '<=', 'Gt': '>', 'GtE': '>=',
        'Eq': '==', 'NotEq': '!='}


def emit(node: ast.expr, gen: 'GeneratorLLVM') -> ir.Value:
    if isinstance(node, ast.Constant):
        return _const(node.value, gen)
    if isinstance(node, ast.Name):
        if node.id in gen.macros:
            return ir.Constant(I32, gen.macros[node.id])
        assert gen.builder is not None
        v = gen.builder.load(gen._lookup(node.id))
        # 指针变量登记的是被指向类型的符号，供 p[i]/getval 传播
        gen.mark(v, gen.name_sign(node.id))
        return v
    if isinstance(node, ast.UnaryOp):
        return _unary(node, gen)
    if isinstance(node, ast.BinOp):
        return _binop(node, gen)
    if isinstance(node, ast.Compare):
        return _compare(node, gen)
    if isinstance(node, ast.Call):
        return call(node, gen)
    if isinstance(node, ast.Subscript):
        ptr = gen.lvalue_ptr(node)
        assert gen.builder is not None
        v = gen.builder.load(ptr)
        gen.mark(v, gen.sign_of(ptr))
        return v
    raise ValueError(f'unsupported expr: {ast.dump(node)}')


def _const(v, gen: 'GeneratorLLVM') -> ir.Value:
    if v is True:
        return ir.Constant(I32, 1)
    if v is False or v is None:
        return ir.Constant(I32, 0)
    if isinstance(v, int):
        return ir.Constant(I32, v)
    if isinstance(v, float):
        return ir.Constant(ir.DoubleType(), v)
    if isinstance(v, str):
        return _string_ptr(v, gen)
    raise ValueError(f'unsupported constant: {ast.dump(v)!r}')


def _string_ptr(s: str, gen: 'GeneratorLLVM') -> ir.Value:
    assert gen.builder is not None
    gen._str_id += 1
    n = len(s.encode()) + 1
    arr = ir.ArrayType(I8, n)
    g = ir.GlobalVariable(gen.module, arr, f'.str{gen._str_id}')
    g.linkage = 'private'
    g.unnamed_addr = True
    g.initializer = ir.Constant(
        arr, [ir.Constant(I8, b) for b in s.encode()] + [ir.Constant(I8, 0)])
    z = ir.Constant(I32, 0)
    return gen.builder.gep(g, [z, z])


def _unary(node: ast.UnaryOp, gen: 'GeneratorLLVM') -> ir.Value:
    assert gen.builder is not None
    v = emit(node.operand, gen)
    if isinstance(node.op, ast.UAdd):
        return v
    if isinstance(node.op, ast.USub):
        r = _neg(v, gen)
        gen.mark(r, gen.sign_of(v))
        return r
    if isinstance(node.op, ast.Not):
        # i1 结果按无符号标记：zext 到 i32 得 0/1（sext 会变 -1）
        if isinstance(v.type, ir.IntType):
            r = gen.builder.icmp_signed('==', v, ir.Constant(v.type, 0))
        else:
            r = gen.builder.fcmp_ordered('oeq', v, ir.Constant(v.type, 0.0))
        gen.mark(r, True)
        return r
    raise ValueError(f'unsupported unary op: {ast.dump(node.op)}')


def _neg(v: ir.Value, gen: 'GeneratorLLVM') -> ir.Value:
    assert gen.builder is not None
    if isinstance(v.type, ir.IntType):
        return gen.builder.sub(ir.Constant(v.type, 0), v)
    return gen.builder.fsub(ir.Constant(v.type, 0.0), v)


def _binop(node: ast.BinOp, gen: 'GeneratorLLVM') -> ir.Value:
    assert gen.builder is not None
    name = type(node.op).__name__
    if name not in BINOPS:
        raise ValueError(f'unsupported binop: {name}')
    l = emit(node.left, gen)
    r = emit(node.right, gen)
    ty = _common_ty(l.type, r.type)
    l_un, r_un = gen.sign_of(l), gen.sign_of(r)
    l = gen.coerce(l, ty)
    r = gen.coerce(r, ty)
    gen.mark(l, l_un)
    gen.mark(r, r_un)
    if isinstance(ty, ir.IntType):
        un = l_un or r_un
        # 移位结果符号取左操作数；除法/取模任一侧无符号即无符号
        if name == 'Div':
            op = 'udiv' if un else 'sdiv'
        elif name == 'Mod':
            op = 'urem' if un else 'srem'
        elif name == 'RShift':
            op = 'lshr' if l_un else 'ashr'
        else:
            op = BINOPS[name]
        res = getattr(gen.builder, op)(l, r)
        gen.mark(res, l_un if name in ('LShift', 'RShift') else un)
        return res
    # 浮点
    m = {'Add': 'fadd', 'Sub': 'fsub', 'Mult': 'fmul',
         'Div': 'fdiv', 'Mod': 'frem'}.get(name)
    if m is None:
        raise ValueError(f'unsupported float binop: {name}')
    return getattr(gen.builder, m)(l, r)


def _common_ty(lt: ir.Type, rt: ir.Type) -> ir.Type:
    if lt == rt:
        return lt
    if isinstance(lt, ir.IntType) and isinstance(rt, ir.IntType):
        return lt if lt.width >= rt.width else rt
    if isinstance(lt, ir.DoubleType) or isinstance(rt, ir.DoubleType):
        return ir.DoubleType()
    if isinstance(lt, ir.FloatType) or isinstance(rt, ir.FloatType):
        return ir.FloatType()
    raise ValueError(f'incompatible operand types: {lt} vs {rt}')


def _compare(node: ast.Compare, gen: 'GeneratorLLVM') -> ir.Value:
    # 链式比较 a < b < c -> (a<b) & (b<c)，结果 i1
    assert gen.builder is not None
    result = None
    left = node.left
    for op, comp in zip(node.ops, node.comparators):
        name = type(op).__name__
        if name in ('Is', 'IsNot'):
            name = 'Eq' if name == 'Is' else 'NotEq'
        l = emit(left, gen)
        r = emit(comp, gen)
        ty = _common_ty(l.type, r.type)
        un = gen.sign_of(l) or gen.sign_of(r)
        l = gen.coerce(l, ty)
        r = gen.coerce(r, ty)
        if isinstance(ty, ir.IntType):
            c = (gen.builder.icmp_unsigned if un
                 else gen.builder.icmp_signed)(ICMP[name], l, r)
        else:
            c = gen.builder.fcmp_ordered(FCMP[name], l, r)
        result = c if result is None else gen.builder.and_(result, c)
        left = comp
    gen.mark(result, True)  # i1 结果按无符号标记（zext -> 0/1）
    return result


def _c_attr(func: ast.expr) -> str | None:
    if (isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id == 'c'):
        return func.attr
    return None


def call(node: ast.Call, gen: 'GeneratorLLVM') -> ir.Value:
    assert gen.builder is not None
    if node.keywords:
        raise ValueError('keyword arguments not supported yet')
    cattr = _c_attr(node.func)
    if cattr == 'getadr':
        if len(node.args) != 1:
            raise ValueError('c.getadr takes exactly one argument')
        return gen.lvalue_ptr(node.args[0])
    if cattr == 'getval':
        if len(node.args) != 1:
            raise ValueError('c.getval takes exactly one argument')
        p = emit(node.args[0], gen)
        if not isinstance(p.type, ir.PointerType):
            raise ValueError('c.getval of non-pointer')
        v = gen.builder.load(p)
        gen.mark(v, gen.sign_of(p))
        return v
    if cattr == 'byref':
        # 到达这里说明不在调用参数位置（参数位由 _arg_value 拦截）
        raise ValueError('c.byref only allowed as a function argument')
    # 普通调用
    func = node.func
    if isinstance(func, ast.Name):
        fname = func.id
    elif (isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id in gen.imports):
        fname = func.attr
    else:
        raise ValueError(f'unsupported call target: {ast.dump(func)}')

    args = [_arg_value(a, gen) for a in node.args]
    if fname in gen.funcs:
        fn = gen.funcs[fname]
    else:
        fn = ext_decl(fname, gen)
    res = gen.builder.call(fn, args, '')
    gen.mark(res, gen.func_sign.get(fname, False))
    return res


def _arg_value(node: ast.expr, gen: 'GeneratorLLVM') -> ir.Value:
    # 调用参数：c.byref -> 指针，其它正常求值
    if (isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == 'byref'
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == 'c'):
        if node.keywords or len(node.args) != 1:
            raise ValueError('c.byref takes exactly one argument')
        return gen.lvalue_ptr(node.args[0])
    return emit(node, gen)


def ext_decl(name: str, gen: 'GeneratorLLVM') -> ir.Function:
    # 外部函数统一按 i32 (...) 声明（i386 cdecl 全栈传参，签名宽松）
    if name not in gen.ext:
        fty = ir.FunctionType(I32, [], var_arg=True)
        gen.ext[name] = ir.Function(gen.module, fty, name)
    return gen.ext[name]
