import ast
from typing import TYPE_CHECKING
from llvmlite import ir

from parse import ctype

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


def _qual_path(node: ast.expr, gen: 'GeneratorLLVM') -> str | None:
    # a.b.c -> 'a.b.c'；仅当最左基座是 imports 里的模块绑定名
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name) and node.id in gen.imports:
        parts.append(node.id)
        return '.'.join(reversed(parts))
    return None


def _mod_prefix(path: str, gen: 'GeneratorLLVM') -> str | None:
    # path 的最长已注册模块前缀（'a.b.c' -> 'a.b'），用于报错定位
    parts = path.split('.')
    for i in range(len(parts) - 1, 0, -1):
        p = '.'.join(parts[:i])
        if p in gen.qual_mods:
            return p
    return None


def _func_of_name(name: str, gen: 'GeneratorLLVM') -> ir.Function | None:
    # 函数名作为值（函数指针）：本地定义 > from-import > 符号去重表 >
    # 惰性外部声明。ir.Function 本身就是函数指针值。
    return (gen.funcs.get(name) or gen.imported_funcs.get(name)
            or gen.sym_funcs.get(name) or gen.ext.get(name))


def func_value(node: ast.expr,
               gen: 'GeneratorLLVM') -> ir.Function | None:
    # 表达式 -> 函数值；Name / m.f（本地模块 typed declare 或
    # 未解析模块的外部符号）。不支持的形态返回 None。
    if isinstance(node, ast.Name):
        return _func_of_name(node.id, gen)
    if isinstance(node, ast.Attribute):
        path = _qual_path(node, gen)
        if path is not None:
            fn = gen.qual_funcs.get(path)
            if fn is not None:
                return fn
            if _mod_prefix(path, gen) is None:
                # 未解析模块（stdio 等）：m.f -> 外部符号 f，
                # 与 m.f() 直接调用的 ext_decl 路径一致
                return ext_decl(node.attr, gen)
    return None


def emit(node: ast.expr, gen: 'GeneratorLLVM') -> ir.Value:
    if isinstance(node, ast.Starred):
        raise ValueError('line %d: *p dereference is not supported; '
                         'use c.getval(p) or p[0]' % node.lineno)
    if isinstance(node, ast.Constant):
        if (isinstance(node.value, str)
                and getattr(node, '_p2l_char', False)):
            # 'x' 字符字面量 -> i32 常量（C 整型提升）；多字符报错
            v = node.value
            if len(v) != 1:
                raise ValueError(
                    'line %d: single-quoted literal must be one char; '
                    'use "..." for strings' % node.lineno)
            return ir.Constant(I32, ord(v))
        return _const(node.value, gen)
    if isinstance(node, ast.Name):
        if node.id in gen.macros:
            return ir.Constant(I32, gen.macros[node.id])
        try:
            ptr = gen._lookup(node.id)
        except ValueError:
            # 非变量：函数名作为值 -> 函数指针（ir.Function）；
            # 模块级 init 也走这里（无 builder 也能取函数值）
            fn = _func_of_name(node.id, gen)
            if fn is None:
                raise
            gen.mark(fn, gen.func_sign.get(node.id, False))
            return fn
        assert gen.builder is not None
        pt = ptr.type.pointee
        if isinstance(pt, ir.ArrayType):
            # 数组名在表达式上下文衰变为首元素指针（C 语义）
            v = gen.builder.bitcast(ptr, ir.PointerType(pt.element))
        else:
            v = gen.builder.load(ptr)
        # 指针变量登记的是被指向类型的符号，供 p[i]/getval 传播
        gen.mark(v, gen.name_sign(node.id))
        return v
    if isinstance(node, ast.UnaryOp):
        return _unary(node, gen)
    if isinstance(node, ast.BinOp):
        return _binop(node, gen)
    if isinstance(node, ast.Compare):
        return _compare(node, gen)
    if isinstance(node, ast.BoolOp):
        return _boolop(node, gen)
    if isinstance(node, ast.Call):
        return call(node, gen)
    if isinstance(node, ast.Subscript):
        ptr = gen.lvalue_ptr(node)
        assert gen.builder is not None
        pt = ptr.type.pointee
        if isinstance(pt, ir.ArrayType):
            # arr2d[i] / p[i]（p 为指针到数组）：行数组衰变为元素指针
            v = gen.builder.bitcast(ptr, ir.PointerType(pt.element))
        else:
            v = gen.builder.load(ptr)
        gen.mark(v, gen.sign_of(ptr))
        return v
    if isinstance(node, ast.Attribute):
        # m.NAME / a.b.NAME：import 的模块限定全局变量 / c.Define 宏
        path = _qual_path(node, gen)
        if path is not None:
            if path in gen.qual_macros:
                return ir.Constant(I32, gen.qual_macros[path])
            g = gen.qual_globals.get(path)
            if g is not None:
                assert gen.builder is not None
                pt = g.type.pointee
                if isinstance(pt, ir.ArrayType):
                    v = gen.builder.bitcast(
                        g, ir.PointerType(pt.element))
                else:
                    v = gen.builder.load(g)
                gen.mark(v, gen.qual_signs.get(path, False))
                return v
            fn = gen.qual_funcs.get(path)
            if fn is not None:
                # m.f 作为值 -> 函数指针
                gen.mark(fn, gen.func_sign.get(path, False))
                return fn
            pre = _mod_prefix(path, gen)
            if pre is not None:
                raise ValueError(
                    f"module '{pre}' has no name "
                    f"'{path[len(pre) + 1:]}'")
            # 未解析模块的 m.f -> 外部函数符号 f（同 m.f() 调用路径）
            return ext_decl(node.attr, gen)
        raise ValueError(f'unsupported expr: {ast.dump(node)}')
    if isinstance(node, ast.IfExp):
        from parse import ifexp   # 延迟导入避免 expr<->ifexp 循环
        return ifexp.visit(node, gen)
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
    if isinstance(node.op, ast.Invert):
        # ~x == x ^ -1（按位取反）；浮点不支持
        if not isinstance(v.type, ir.IntType):
            raise ValueError('~ only supports integer types')
        r = gen.builder.xor(v, ir.Constant(v.type, -1))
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
    name = type(node.op).__name__
    if name == 'FloorDiv':
        name = 'Div'   # 与 / 一致走 sdiv（截断语义）
    if name not in BINOPS:
        raise ValueError(f'unsupported binop: {name}')
    l = emit(node.left, gen)
    r = emit(node.right, gen)
    return _binop_vals(name, l, r, gen)


def _binop_vals(name: str, l: ir.Value, r: ir.Value,
                gen: 'GeneratorLLVM') -> ir.Value:
    # name 为 BINOPS 键；l/r 已是求值结果（AugAssign 复用此路径）
    assert gen.builder is not None
    if name in ('Add', 'Sub'):
        pv = _ptr_arith(name, l, r, gen)
        if pv is not None:
            return pv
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


def _ptr_arith(name: str, l: ir.Value, r: ir.Value,
               gen: 'GeneratorLLVM') -> ir.Value | None:
    # C 指针算术：p+n / n+p / p-n 按元素大小 GEP（与 p[i] 同路径）；
    # p-q 得元素个数差（ptrdiff）。非指针组合返回 None 走常规路径。
    lp = isinstance(l.type, ir.PointerType)
    rp = isinstance(r.type, ir.PointerType)
    li = isinstance(l.type, ir.IntType)
    ri = isinstance(r.type, ir.IntType)
    if name == 'Add':
        if lp and ri:
            return _ptr_add(l, r, gen)
        if rp and li:
            return _ptr_add(r, l, gen)
    elif name == 'Sub':
        if lp and ri:
            return _ptr_add(l, r, gen, neg=True)
        if lp and rp:
            return _ptr_diff(l, r, gen)
    return None


def _ptr_add(p: ir.Value, n: ir.Value,
             gen: 'GeneratorLLVM', neg: bool = False) -> ir.Value:
    # p + n / p - n：GEP 按 pointee 大小缩放（等价 p[n] / p[-n]）
    assert gen.builder is not None
    idx = gen.coerce(n, I32)
    if neg:
        idx = gen.builder.sub(ir.Constant(I32, 0), idx)
    res = gen.builder.gep(p, [idx])
    gen.mark(res, gen.sign_of(p))
    return res


def _ptr_diff(l: ir.Value, r: ir.Value,
              gen: 'GeneratorLLVM') -> ir.Value:
    # p - q：字节差 / 元素大小 = 元素个数（C ptrdiff 语义）
    assert gen.builder is not None
    d = gen.builder.sub(
        gen.builder.ptrtoint(l, I32),
        gen.builder.ptrtoint(r, I32))
    size = _type_size(l.type.pointee)
    if size != 1:
        d = gen.builder.sdiv(d, ir.Constant(I32, size))
    gen.mark(d, False)   # ptrdiff 有符号
    return d


def _type_size(ty: ir.Type) -> int:
    # 类型字节数（i386 数据布局）；struct/union 后续在此扩展
    if isinstance(ty, ir.IntType):
        return ty.width // 8
    if isinstance(ty, ir.PointerType):
        return 4
    if isinstance(ty, ir.DoubleType):
        return 8
    if isinstance(ty, ir.FloatType):
        return 4
    if isinstance(ty, ir.ArrayType):
        return ty.count * _type_size(ty.element)
    raise ValueError(f'no size for type: {ty}')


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
    # 链式比较 a < b < c：每个操作数只求值一次（中间值以 SSA 复用），
    # 后续比较只在前一个比较为真时才求值——c() 在 a<b 为假时不执行，
    # 与 Python 短路语义一致。结果 i1。
    assert gen.builder is not None
    b = gen.builder

    def cmp_once(l_val: ir.Value, op: ast.cmpop,
                 comp: ast.expr) -> tuple[ir.Value, ir.Value]:
        name = type(op).__name__
        if name in ('Is', 'IsNot'):
            name = 'Eq' if name == 'Is' else 'NotEq'
        r = emit(comp, gen)
        r_sign = gen.sign_of(r)
        # 指针 vs 整型常量 0：按 C 语义转 (T*)0（NULL 比较），
        # 只对常量 0 放行；指针 vs 变量仍报类型错误
        if isinstance(l_val.type, ir.PointerType) \
                and isinstance(r.type, ir.IntType) \
                and isinstance(r, ir.Constant) and r.constant == 0:
            r = gen.builder.inttoptr(r, l_val.type)
        elif isinstance(r.type, ir.PointerType) \
                and isinstance(l_val.type, ir.IntType) \
                and isinstance(l_val, ir.Constant) and l_val.constant == 0:
            l_val = gen.builder.inttoptr(l_val, r.type)
        ty = _common_ty(l_val.type, r.type)
        un = gen.sign_of(l_val) or r_sign
        l = gen.coerce(l_val, ty)
        r = gen.coerce(r, ty)
        gen.mark(r, r_sign)   # 供下一段比较 sign_of 使用
        if isinstance(ty, ir.IntType):
            c = (b.icmp_unsigned if un
                 else b.icmp_signed)(ICMP[name], l, r)
        elif isinstance(ty, ir.PointerType):
            c = b.icmp_unsigned(ICMP[name], l, r)
        else:
            c = b.fcmp_ordered(FCMP[name], l, r)
        return c, r

    pairs = list(zip(node.ops, node.comparators))
    prev_c, prev_val = cmp_once(emit(node.left, gen),
                                pairs[0][0], pairs[0][1])
    if len(pairs) == 1:
        gen.mark(prev_c, True)  # i1 结果按无符号标记（zext -> 0/1）
        return prev_c

    # 短路：第 i 个比较（i>=1）只在前一个比较为真时进入 guard 块
    # 求值；任一假边汇入 done 并贡献 false，最后一个真值边贡献
    # 末次比较结果。
    fn = b.function
    done = fn.append_basic_block('cmp.done')
    I1 = ir.IntType(1)
    false_c = ir.Constant(I1, 0)
    false_in: list[tuple[ir.Value, ir.Block]] = []
    last_blk = None
    for i, (op, comp) in enumerate(pairs[1:]):
        guard = fn.append_basic_block(f'cmp.{i + 1}')
        false_in.append((false_c, b.block))
        b.cbranch(prev_c, guard, done)
        b.position_at_end(guard)
        prev_c, prev_val = cmp_once(prev_val, op, comp)
        last_blk = b.block
    b.branch(done)

    b.position_at_end(done)
    phi = b.phi(I1, '')
    for val, blk in false_in:
        phi.add_incoming(val, blk)
    phi.add_incoming(prev_c, last_blk)
    gen.mark(phi, True)
    return phi


def to_bool(v: ir.Value, gen: 'GeneratorLLVM') -> ir.Value:
    # 条件归一化为 i1：比较/boolop/not 已是 i1；int 判 !=0；float 判 !=0.0
    assert gen.builder is not None
    if isinstance(v.type, ir.IntType):
        if v.type.width == 1:
            return v
        return gen.builder.icmp_signed('!=', v, ir.Constant(v.type, 0))
    if isinstance(v.type, ir.PointerType):
        return gen.builder.icmp_unsigned(
            '!=', v, ir.Constant(v.type, None))   # p != null
    return gen.builder.fcmp_ordered('!=', v, ir.Constant(v.type, 0.0))


def _bool_const(ty: ir.Type, truth: bool) -> ir.Value:
    if isinstance(ty, ir.IntType):
        return ir.Constant(ty, 1 if truth else 0)
    return ir.Constant(ty, 1.0 if truth else 0.0)


def _boolop(node: ast.BoolOp, gen: 'GeneratorLLVM') -> ir.Value:
    # and/or 短路：and -> b if a else False；or -> True if a else b。
    # 每个操作数只在前一个为真/假时才进入对应 guard 块求值。
    assert gen.builder is not None
    b = gen.builder
    fn = b.function
    is_and = isinstance(node.op, ast.And)
    acc = emit(node.values[0], gen)
    for val_expr in node.values[1:]:
        cond = to_bool(acc, gen)
        if is_and:
            # 真 -> 求值下一个操作数；假 -> 直接汇合，贡献 False
            eval_bb = fn.append_basic_block('bool.eval')
            merge_bb = fn.append_basic_block('bool.merge')
            false_src = b.block
            b.cbranch(cond, eval_bb, merge_bb)
            b.position_at_end(eval_bb)
            v = emit(val_expr, gen)
            # 嵌套 and/or 会留下自己的 merge 块：phi 前驱必须是
            # emit 后的实际块，而非 eval_bb
            pred_bb = b.block
            b.branch(merge_bb)
            b.position_at_end(merge_bb)
            phi = b.phi(v.type, '')
            phi.add_incoming(_bool_const(v.type, False), false_src)
            phi.add_incoming(v, pred_bb)
        else:
            # 真 -> 汇合，贡献 True；假 -> 求值下一个操作数
            true_bb = fn.append_basic_block('bool.true')
            eval_bb = fn.append_basic_block('bool.eval')
            merge_bb = fn.append_basic_block('bool.merge')
            b.cbranch(cond, true_bb, eval_bb)
            b.position_at_end(true_bb)
            b.branch(merge_bb)
            b.position_at_end(eval_bb)
            v = emit(val_expr, gen)
            pred_bb = b.block
            b.branch(merge_bb)
            b.position_at_end(merge_bb)
            phi = b.phi(v.type, '')
            phi.add_incoming(_bool_const(v.type, True), true_bb)
            phi.add_incoming(v, pred_bb)
        acc = phi
    gen.mark(acc, True)
    return acc


def _declared_type(name: str, gen: 'GeneratorLLVM') -> ir.Type | None:
    # 变量名 -> 声明的 LLVM 类型（vtypes 与 vars 平行，取最内层作用域）
    for i in range(len(gen.vars) - 1, -1, -1):
        if name in gen.vars[i]:
            return gen.vtypes[i].get(name)
    return None


def _looks_like_type(node: ast.expr) -> bool:
    # 类型表达式的叶子必须是 t.*/c.* 属性或 int/float 内建别名
    # （可带下标 / | 链）；用于把 sizeof 的实参分成
    # 「类型注解」与「其它表达式」
    if isinstance(node, ast.Name):
        return node.id in ctype.PY_ALIASES
    if isinstance(node, ast.Attribute):
        return isinstance(node.value, ast.Name) \
            and node.value.id in ('t', 'c', 'builtin')
    if isinstance(node, ast.Subscript):
        return _looks_like_type(node.value)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _looks_like_type(node.left) and _looks_like_type(node.right)
    return False


def _sizeof(arg: ast.expr, gen: 'GeneratorLLVM') -> ir.Value:
    # c.sizeof(T) / c.sizeof(var)：编译期 i32 常量，不产生指令
    if isinstance(arg, ast.Name) and not _looks_like_type(arg):
        ty = _declared_type(arg.id, gen)
        if ty is None:
            raise ValueError(f'c.sizeof: unknown name {arg.id!r}')
    elif _looks_like_type(arg):
        try:
            ty, _ = ctype.ir_type_sign(arg, gen)
        except ValueError as e:
            raise ValueError(f'c.sizeof: {e}')
    else:
        raise ValueError(
            'c.sizeof expects a type or a variable name, '
            f'got {ast.dump(arg)}')
    if isinstance(ty, ir.VoidType):
        raise ValueError('c.sizeof: void has no size')
    r = ir.Constant(I32, _type_size(ty))
    gen.mark(r, True)   # sizeof 结果无符号（同 C size_t）
    return r


def _c_attr(func: ast.expr) -> str | None:
    if (isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id == 'c'):
        return func.attr
    return None


def _asm_attr(func: ast.expr) -> str | None:
    if (isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id == 'asm'):
        return func.attr
    return None


def _builtin_attr(func: ast.expr) -> str | None:
    if (isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id == 'builtin'):
        return func.attr
    return None


_ASM_BUILTINS = {'cli', 'sti'}


def _asm_call(attr: str, node: ast.Call, gen: 'GeneratorLLVM') -> ir.Value:
    # asm.cli()/asm.sti() -> call void asm sideeffect "cli", ""()
    if attr not in _ASM_BUILTINS:
        raise ValueError(f'asm.{attr} not implemented yet')
    if node.keywords or node.args:
        raise ValueError(f'asm.{attr} takes no arguments')
    assert gen.builder is not None
    a = ir.InlineAsm(
        ir.FunctionType(ir.VoidType(), []), attr, '', side_effect=True)
    gen.builder.call(a, [])
    return ir.Constant(I32, 0)   # void：占位值，语句位被丢弃


def _va_intrinsic(name: str, gen: 'GeneratorLLVM') -> ir.Function:
    # llvm.va_start/va_end：declare void @llvm.va_*(i8*)
    if name not in gen.va_intr:
        fty = ir.FunctionType(ir.VoidType(), [ir.PointerType(I8)])
        gen.va_intr[name] = ir.Function(gen.module, fty, name)
    return gen.va_intr[name]


def _va_lvalue(ap: ast.expr, what: str,
               gen: 'GeneratorLLVM') -> ir.Value:
    # va_* 的 ap/dst 必须是 lvalue（游标要写回）
    if not isinstance(ap, (ast.Name, ast.Subscript, ast.Attribute)):
        raise ValueError(f'builtin.{what}: ap must be an lvalue')
    return gen.lvalue_ptr(ap)


def _va_list_addr(ap: ast.expr, what: str,
                  gen: 'GeneratorLLVM') -> ir.Value:
    # va_list 变量（i8* alloca/全局）的地址，位转 i8* 供 intrinsic
    assert gen.builder is not None
    return gen.builder.bitcast(_va_lvalue(ap, what, gen),
                               ir.PointerType(I8))


def _va_start(node: ast.Call, gen: 'GeneratorLLVM') -> ir.Value:
    # builtin.va_start(ap, last)：i386 上 last 忽略；
    # llvm.va_start(&ap) 把首个变参栈地址写进 ap
    if node.keywords or len(node.args) != 2:
        raise ValueError('builtin.va_start takes (ap, last)')
    # last 必须是当前函数最后一个固定形参名（C 语义；
    # i386 llvm.va_start 本身不用它，仅作检查）
    last = node.args[1]
    params = gen.func_params.get(gen.cur_func, [])
    if not isinstance(last, ast.Name) or not params \
            or last.id != params[-1]:
        raise ValueError(
            'builtin.va_start: last must be the last named '
            'parameter'
            + (f' ({params[-1]!r})' if params else ''))
    assert gen.builder is not None
    gen.builder.call(_va_intrinsic('llvm.va_start', gen),
                     [_va_list_addr(node.args[0], 'va_start', gen)])
    return ir.Constant(I32, 0)


def _va_end(node: ast.Call, gen: 'GeneratorLLVM') -> ir.Value:
    if node.keywords or len(node.args) != 1:
        raise ValueError('builtin.va_end takes (ap)')
    assert gen.builder is not None
    gen.builder.call(_va_intrinsic('llvm.va_end', gen),
                     [_va_list_addr(node.args[0], 'va_end', gen)])
    return ir.Constant(I32, 0)


def _va_copy(node: ast.Call, gen: 'GeneratorLLVM') -> ir.Value:
    # builtin.va_copy(dst, src)：va_list 是 i8* 游标，按值拷贝
    if node.keywords or len(node.args) != 2:
        raise ValueError('builtin.va_copy takes (dst, src)')
    assert gen.builder is not None
    gen.builder.store(emit(node.args[1], gen),
                      _va_lvalue(node.args[0], 'va_copy', gen))
    return ir.Constant(I32, 0)


def _va_arg(ap: ast.expr, ty_ann: ast.expr,
            gen: 'GeneratorLLVM') -> ir.Value:
    # builtin.va_arg(ap, T) / builtin.va_arg[T](ap)：
    # i386 cdecl 变参全在栈上 —— ap 是 i8* 游标，
    # load 当前值 -> 按 T 位转 load -> 游标 += sizeof(T)
    ty, sign = ctype.ir_type_sign(ty_ann, gen)
    if isinstance(ty, ir.VoidType):
        raise ValueError('builtin.va_arg: void has no size')
    if isinstance(ty, ir.IntType) and ty.width < 32:
        # C default argument promotion：char/short 实参按 int 传，
        # va_arg 必须按 >=4 字节类型读，否则游标错位
        raise ValueError(
            'builtin.va_arg: narrow int promoted to int; '
            'use t.CInt32 or wider')
    if isinstance(ty, ir.IntType):
        size = ty.width // 8
    elif isinstance(ty, ir.PointerType):
        size = 4
    elif isinstance(ty, ir.FloatType):
        size = 4
    elif isinstance(ty, ir.DoubleType):
        size = 8
    else:
        raise ValueError(f'builtin.va_arg: unsupported type {ty}')
    assert gen.builder is not None
    slot = _va_lvalue(ap, 'va_arg', gen)   # i8**（va_list 变量）
    cur = gen.builder.load(slot)       # i8*
    v = gen.builder.load(
        gen.builder.bitcast(cur, ir.PointerType(ty)))
    gen.builder.store(
        gen.builder.gep(cur, [ir.Constant(I32, size)]), slot)
    gen.mark(v, sign)
    return v


def _builtin_call(attr: str, node: ast.Call,
                  gen: 'GeneratorLLVM') -> ir.Value:
    if attr == 'va_start':
        return _va_start(node, gen)
    if attr == 'va_end':
        return _va_end(node, gen)
    if attr == 'va_copy':
        return _va_copy(node, gen)
    if attr == 'va_arg':
        if node.keywords or len(node.args) != 2:
            raise ValueError(
                'builtin.va_arg takes (ap, type) or va_arg[T](ap)')
        return _va_arg(node.args[0], node.args[1], gen)
    raise ValueError(f'builtin.{attr} not implemented yet')


def _cast(ann: ast.expr, node: ast.Call, gen: 'GeneratorLLVM') -> ir.Value:
    # c.cast[T](x) -> (T)x：按目标 C 类型 coerce（int 截断/符号扩展、
    # ptrtoint/inttoptr/bitcast、int<->float），结果符号取目标类型
    if node.keywords or len(node.args) != 1:
        raise ValueError('c.cast takes exactly one argument')
    ty, sign = ctype.ir_type_sign(ann, gen)
    v = emit(node.args[0], gen)
    if isinstance(ty, ir.VoidType):
        return v        # (void)expr：只保留副作用，值由调用方丢弃
    r = gen.coerce(v, ty)
    gen.mark(r, sign)
    return r


def call(node: ast.Call, gen: 'GeneratorLLVM') -> ir.Value:
    assert gen.builder is not None
    f = node.func
    # builtin.va_arg[T](ap)：func 是 Subscript，先于属性分派
    if isinstance(f, ast.Subscript) and isinstance(f.value, ast.Attribute) \
            and f.value.attr == 'va_arg' \
            and isinstance(f.value.value, ast.Name) \
            and f.value.value.id == 'builtin':
        if node.keywords or len(node.args) != 1:
            raise ValueError('builtin.va_arg[T] takes exactly one argument')
        return _va_arg(node.args[0], f.slice, gen)
    # c.cast[T](x) -> (T)x：func 是 Subscript，先于 _c_attr 分派
    if isinstance(f, ast.Subscript) and isinstance(f.value, ast.Attribute) \
            and f.value.attr == 'cast' \
            and isinstance(f.value.value, ast.Name) \
            and f.value.value.id == 'c':
        return _cast(f.slice, node, gen)
    cattr = _c_attr(node.func)
    if cattr == 'cast':
        raise ValueError('c.cast requires a type subscript: c.cast[T](x)')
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
    if cattr in ('left_add', 'right_add', 'left_sub', 'right_sub'):
        return _incdec(node, gen, cattr)
    if cattr == 'sizeof':
        if node.keywords or len(node.args) != 1:
            raise ValueError('c.sizeof takes exactly one argument')
        return _sizeof(node.args[0], gen)
    aattr = _asm_attr(node.func)
    if aattr is not None:
        return _asm_call(aattr, node, gen)
    battr = _builtin_attr(node.func)
    if battr is not None:
        return _builtin_call(battr, node, gen)
    # 间接调用：func 位置是函数指针（变量/下标/表达式结果）
    fval = _call_target_value(node.func, gen)
    if fval is not None:
        return _indirect_call(node, fval, gen)
    # 普通调用
    func = node.func
    if isinstance(func, ast.Name):
        fname = func.id
        if any(func.id in s for s in gen.vars):
            # 变量名不是函数：避免落到 ext_decl 生成幽灵外部符号
            raise ValueError(f'{func.id} is not a function')
    elif isinstance(func, ast.Attribute):
        # m.f() / a.b.f()：本地模块有 typed declare 用全限定名；
        # 已解析模块的未知属性报错；未解析模块（stdio 等）剥前缀走 ext
        path = _qual_path(func, gen)
        if path is None:
            raise ValueError(f'unsupported call target: {ast.dump(func)}')
        if path in gen.qual_funcs:
            fname = path
        else:
            pre = _mod_prefix(path, gen)
            if pre is not None:
                raise ValueError(
                    f"module '{pre}' has no function "
                    f"'{path[len(pre) + 1:]}'")
            fname = func.attr
    else:
        raise ValueError(f'unsupported call target: {ast.dump(func)}')

    pos_args = [_arg_value(a, gen) for a in node.args]
    known = (gen.funcs.get(fname) or gen.imported_funcs.get(fname)
             or gen.qual_funcs.get(fname))
    if known is not None:
        fn = known
        sig = fn.function_type.args
        if node.keywords:
            args = _apply_kwargs(fname, pos_args, node.keywords,
                                 gen.func_params.get(fname, []), gen)
        else:
            vararg = fn.function_type.var_arg
            nfix = len(sig)
            if len(pos_args) < nfix \
                    or (len(pos_args) != nfix and not vararg):
                raise ValueError(
                    f'{fname}: expected {nfix} argument(s), '
                    f'got {len(pos_args)}')
            args = pos_args
        fixed = [gen.coerce(a, t)
                 for a, t in zip(args, sig)]
        # 变参函数：固定参数 coerce，尾部实参按原类型直传
        # （i386 cdecl 全栈传参，va_arg 按声明类型读栈槽）
        args = fixed + (args[len(sig):] if fn.function_type.var_arg
                        else [])
    else:
        if node.keywords:
            raise ValueError(
                f'{fname}: keyword arguments need a known signature '
                f'(defined later in this file)')
        fn = ext_decl(fname, gen)
        args = pos_args
    res = gen.builder.call(fn, args, '')
    gen.mark(res, gen.func_sign.get(fname, False))
    return res


def _funcptr_ty(v: ir.Value) -> ir.FunctionType | None:
    # 值类型是 ret(*)(args) -> FunctionType；否则 None
    t = v.type
    if isinstance(t, ir.PointerType) \
            and isinstance(t.pointee, ir.FunctionType):
        return t.pointee
    return None


def _call_target_value(func: ast.expr,
                       gen: 'GeneratorLLVM') -> ir.Value | None:
    # 判定调用目标 func 是否为函数指针；是则返回其值，否则 None
    # 交回普通调用路径。Name/Attribute 优先按直接调用处理，
    # 只有确认是函数指针类型的变量才截获。
    if isinstance(func, ast.Name):
        for scope in reversed(gen.vars):
            if func.id in scope:
                slot = scope[func.id]
                pt = slot.type.pointee
                if isinstance(pt, ir.PointerType) \
                        and isinstance(pt.pointee, ir.FunctionType):
                    assert gen.builder is not None
                    v = gen.builder.load(slot)
                    gen.mark(v, gen.name_sign(func.id))
                    return v
                return None          # 普通变量 -> 非函数指针
        return None                  # 非变量 -> 函数名走原路径
    if isinstance(func, ast.Attribute):
        return None                  # m.f() 走直接调用路径
    # 任意表达式：fp[i]() / get_fp()() / (a if c else b)()
    v = emit(func, gen)
    if _funcptr_ty(v) is not None:
        return v
    raise ValueError(f'unsupported call target: {ast.dump(func)}')


def _indirect_call(node: ast.Call, fval: ir.Value,
                   gen: 'GeneratorLLVM') -> ir.Value:
    # 通过函数指针值间接调用；签名取自指针类型本身，
    # 做与具名调用相同的元数检查 + 实参 coerce
    assert gen.builder is not None
    fty = _funcptr_ty(fval)
    assert fty is not None
    if node.keywords:
        raise ValueError('function pointer call: keyword arguments '
                         'need a named signature')
    pos_args = [_arg_value(a, gen) for a in node.args]
    sig = fty.args
    nfix = len(sig)
    if len(pos_args) < nfix \
            or (len(pos_args) != nfix and not fty.var_arg):
        raise ValueError(
            f'function pointer call: expected {nfix} argument(s), '
            f'got {len(pos_args)}')
    args = [gen.coerce(a, t) for a, t in zip(pos_args, sig)]
    if fty.var_arg:
        # 变参函数指针：固定参数 coerce，尾部实参按原类型直传
        args += pos_args[nfix:]
    res = gen.builder.call(fval, args, '')
    gen.mark(res, gen.sign_of(fval))
    return res


def _incdec(node: ast.Call, gen: 'GeneratorLLVM', kind: str) -> ir.Value:
    # ++/-- 内建：c.left_add(x)=++x、c.right_add(x)=x++、
    # c.left_sub(x)=--x、c.right_sub(x)=x--。
    # x 为任意 lvalue（Name / p[i] / p[0]）；指针按元素 GEP，
    # 数值类型加减 delta；返回新值（left）或旧值（right）。
    if node.keywords or len(node.args) != 1:
        raise ValueError(f'c.{kind} takes exactly one argument')
    arg = node.args[0]
    ptr = gen.lvalue_ptr(arg)
    gen.check_writable_target(arg, ptr)
    elem = ptr.type.pointee
    old = gen.builder.load(ptr)
    delta = -1 if 'sub' in kind else 1
    if isinstance(elem, ir.PointerType):
        # 指针 ++/--：GEP 一个元素（按 pointee 大小缩放）
        new = gen.builder.gep(old, [ir.Constant(I32, delta)])
    elif isinstance(elem, (ir.IntType, ir.FloatType, ir.DoubleType)):
        one = ir.Constant(old.type,
                          float(delta)
                          if isinstance(old.type,
                                        (ir.FloatType, ir.DoubleType))
                          else delta)
        new = gen.builder.add(old, one)
    else:
        raise ValueError(f'c.{kind} of unsupported type {elem}')
    gen.builder.store(new, ptr)
    sign = (gen.name_sign(arg.id) if isinstance(arg, ast.Name)
            else gen.sign_of(ptr))
    gen.mark(old, sign)
    gen.mark(new, sign)
    return new if kind.startswith('left') else old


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


def _apply_kwargs(fname: str, pos: list, kws: list, names: list[str],
                  gen: 'GeneratorLLVM') -> list:
    # f(1, b=2)：位置实参占前 k 形参，关键词按名归位。
    # 无默认值支持——缺参/重名/未知名都报错。
    n = len(names)
    if len(pos) > n:
        raise ValueError(
            f'{fname}: expected at most {n} argument(s), '
            f'got {len(pos)} positional')
    args: list = list(pos) + [None] * (n - len(pos))
    for k in kws:
        if k.arg is None:
            raise ValueError('f(**kw) not supported')
        if k.arg not in names:
            raise ValueError(
                f"{fname}: unexpected keyword argument '{k.arg}'")
        idx = names.index(k.arg)
        if idx < len(pos) or args[idx] is not None:
            raise ValueError(
                f"{fname}: multiple values for argument '{k.arg}'")
        args[idx] = _arg_value(k.value, gen)
    missing = [names[i] for i, a in enumerate(args) if a is None]
    if missing:
        raise ValueError(
            f"{fname}: missing argument(s): {', '.join(missing)}")
    return args


def ext_decl(name: str, gen: 'GeneratorLLVM') -> ir.Function:
    # 外部函数统一按 i32 (...) 声明（i386 cdecl 全栈传参，签名宽松）
    if name not in gen.ext:
        fty = ir.FunctionType(I32, [], var_arg=True)
        gen.ext[name] = ir.Function(gen.module, fty, name)
    return gen.ext[name]
