import ast
from llvmlite import ir

# c.Static[T] / c.Extern[T] / c.Volatile[T] / c.Const[T] 注解包装：
# 剥掉外层资格注解，返回 (内层类型表达式, 资格集合)。
# 资格也可以不写下标、直接混进 | 链：t.CInt32 | c.Volatile、
# c.Static[c.Volatile | t.CUInt32] 均可（等价 c.Volatile[t.CInt32]）。
# 仅 declare/import 层使用；函数参数/返回注解不支持（由
# ir_type_sign 报 unsupported type expr）。
_QUALS = {'Static', 'Extern', 'Volatile', 'Const'}


def _qual_name(n: ast.expr) -> str | None:
    # c.Static/c.Extern/c.Volatile/c.Const（c 命名空间限定词）
    if not (isinstance(n, ast.Attribute)
            and isinstance(n.value, ast.Name)):
        return None
    if n.value.id == 'c' and n.attr in _QUALS:
        return n.attr
    return None


def _is_qual_attr(n: ast.expr) -> bool:
    # 裸限定词（无下标）：t.CInt32 | c.Volatile / | c.Const 中的形式
    return _qual_name(n) is not None


def _is_qual_sub(n: ast.expr) -> bool:
    # 限定词[...] 包装：c.Volatile[t.CInt32] / c.Const[t.CInt32]
    return (isinstance(n, ast.Subscript)
            and _qual_name(n.value) is not None)


def _flat_or(n: ast.expr) -> list[ast.expr]:
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr):
        return _flat_or(n.left) + _flat_or(n.right)
    return [n]


def _rebuild_or(parts: list[ast.expr]) -> ast.expr:
    out = parts[0]
    for p in parts[1:]:
        out = ast.BinOp(left=out, op=ast.BitOr(), right=p)
    return out


def split_quals(ann: ast.expr | None) -> tuple[ast.expr | None, frozenset]:
    quals: set[str] = set()
    while True:
        # 字符串前向引用："c.Static[t.CInt32]" 先还原再剥
        if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
            try:
                ann = ast.parse(ann.value, mode='eval').body
            except SyntaxError:
                break
            continue
        if _is_qual_sub(ann):
            quals.add(_qual_name(ann.value))
            ann = ann.slice
            continue
        parts = _flat_or(ann)
        qparts = [p for p in parts if _is_qual_attr(p)]
        if not qparts:
            break
        for p in qparts:
            quals.add(_qual_name(p))
        tparts = [p for p in parts if not _is_qual_attr(p)]
        if not tparts:
            raise ValueError('type qualifier without a base type, '
                             'e.g. c.Volatile[t.CInt32]')
        ann = tparts[0] if len(tparts) == 1 else _rebuild_or(tparts)
    return ann, frozenset(quals)


# t.CXxx -> LLVM 类型（m32：long=32 位，long long=64 位）
SCALARS = {
    'CInt8': ir.IntType(8),   'CInt16': ir.IntType(16),
    'CInt32': ir.IntType(32), 'CInt64': ir.IntType(64),
    'CUInt8': ir.IntType(8),  'CUInt16': ir.IntType(16),
    'CUInt32': ir.IntType(32), 'CUInt64': ir.IntType(64),
    'CChar': ir.IntType(8),   'CShort': ir.IntType(16),
    'CInt': ir.IntType(32),   'CLong': ir.IntType(32),
    'CLongLong': ir.IntType(64),
    'CUChar': ir.IntType(8),  'CUShort': ir.IntType(16),
    'CUInt': ir.IntType(32),  'CULong': ir.IntType(32),
    'CULongLong': ir.IntType(64),
    'CFloat': ir.FloatType(), 'CDouble': ir.DoubleType(),
}

# Python 内建名 -> C 类型别名（仅类型注解位置生效；
# i386 上 C int = 32 位，float = 单精度）。int/float 是
# Python 关键字式内建名，只在注解里按 C 语义解释。
PY_ALIASES = {
    'int': (ir.IntType(32), False),    # -> t.CInt32
    'float': (ir.FloatType(), False),  # -> t.CFloat
}


def int_literal(node: ast.expr):
    # c.Define 允许的值：整数字面量（含一元 +/- 符号）；
    # 不含宏引用/二元表达式（求值顺序问题，见 tips.md）。
    # 返回 int 或 None。
    if isinstance(node, ast.Constant) \
            and isinstance(node.value, int) \
            and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.UnaryOp) \
            and isinstance(node.op, (ast.UAdd, ast.USub)):
        v = int_literal(node.operand)
        if v is None:
            return None
        return v if isinstance(node.op, ast.UAdd) else -v
    return None


def _count_const(n: ast.expr, gen) -> int:
    # t.CArrayN[T, N] 的 N：整数字面量 / c.Define 宏 / 常量表达式
    if (isinstance(n, ast.Constant) and isinstance(n.value, int)
            and not isinstance(n.value, bool)):
        return n.value
    if isinstance(n, ast.Name):
        if gen is not None and n.id in gen.macros:
            return gen.macros[n.id]
        raise ValueError(f'array size {n.id!r}: use an integer '
                         'literal or c.Define macro')
    if isinstance(n, ast.UnaryOp):
        v = _count_const(n.operand, gen)
        if isinstance(n.op, ast.USub):
            return -v
        if isinstance(n.op, ast.UAdd):
            return v
        if isinstance(n.op, ast.Invert):
            return ~v
        raise ValueError('unsupported unary op in array size')
    if isinstance(n, ast.BinOp):
        l = _count_const(n.left, gen)
        r = _count_const(n.right, gen)
        if isinstance(n.op, ast.Add):
            return l + r
        if isinstance(n.op, ast.Sub):
            return l - r
        if isinstance(n.op, ast.Mult):
            return l * r
        if isinstance(n.op, ast.FloorDiv):
            if r == 0:
                raise ValueError('division by zero in array size')
            return l // r
        if isinstance(n.op, ast.Mod):
            if r == 0:
                raise ValueError('division by zero in array size')
            return l % r
        if isinstance(n.op, ast.LShift):
            return l << r
        if isinstance(n.op, ast.RShift):
            return l >> r
        if isinstance(n.op, ast.BitOr):
            return l | r
        if isinstance(n.op, ast.BitAnd):
            return l & r
        if isinstance(n.op, ast.BitXor):
            return l ^ r
        raise ValueError('unsupported binop in array size')
    raise ValueError('array size must be an integer constant')


def _is_t_sub(n: ast.expr, names: tuple) -> bool:
    # t.<name>[...] 下标形式（names 内任一）
    return (isinstance(n, ast.Subscript)
            and isinstance(n.value, ast.Attribute)
            and isinstance(n.value.value, ast.Name)
            and n.value.value.id == 't'
            and n.value.attr in names)


def _is_c_const(n: ast.expr) -> bool:
    # c.Const 裸属性或 c.Const[...] 下标（const 限定词）
    if isinstance(n, ast.Attribute):
        return (isinstance(n.value, ast.Name) and n.value.id == 'c'
                and n.attr == 'Const')
    return (isinstance(n, ast.Subscript)
            and isinstance(n.value, ast.Attribute)
            and isinstance(n.value.value, ast.Name)
            and n.value.value.id == 'c'
            and n.value.attr == 'Const')


def ir_type_sign(ann: ast.expr | None,
                 gen=None) -> tuple[ir.Type, bool]:
    # t.CXxx | t.CPtr | ... -> (LLVM 类型, 无符号?)；指针/数组取
    # 被指向基类型的符号。
    # 链上元素两类：标量基类型（唯一）+ t.CPtr 修饰（计数）；
    # t.CPtr[T]/t.CArray[T]/t.CArrayN[T,N] 是自包含类型叶子
    # （递归求值 T），与标量基类型互斥，可再叠 | t.CPtr。
    if ann is None:
        raise ValueError('void return uses ir.VoidType, not ir_type')

    # 字符串注解（前向引用）："t.CInt32" 按类型表达式重新解析，
    # 为 struct 循环引用等场景预留
    if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
        try:
            ann = ast.parse(ann.value, mode='eval').body
        except SyntaxError as e:
            raise ValueError(
                f'invalid type annotation string: {ann.value!r}') from e

    # t.CVoid 裸注解 -> VoidType（仅作返回类型合法；参数/变量由
    # 各调用点拒绝）
    if (isinstance(ann, ast.Attribute)
            and isinstance(ann.value, ast.Name) and ann.value.id == 't'
            and ann.attr == 'CVoid'):
        return ir.VoidType(), False

    base: ir.Type | None = None
    sign = False
    n_ptr = 0
    void_base = False   # t.CVoid 作为基类型 -> void*（LLVM 用 i8* 表示）

    def set_base(ty: ir.Type, s: bool) -> None:
        nonlocal base, sign
        if base is not None or void_base:
            raise ValueError('type expr has multiple base types')
        base, sign = ty, s

    for p in _flat_or(ann):
        # t.CFunc[ret, a1, ...] / t.CFunc[ret, a1, ...，...] ->
        # ret(*)(a1, ...) 函数指针（本身就是指针类型，可再叠 | t.CPtr
        # 得函数指针的指针）。形参按 C 规则：数组衰变、void/函数
        # 类型非法；末尾 ... 表示变参（同 C 的 , ...）。
        if _is_t_sub(p, ('CFunc',)):
            sl = p.slice
            elts = list(sl.elts) if isinstance(sl, ast.Tuple) else [sl]
            if not elts:
                raise ValueError('t.CFunc needs a return type')
            ret, rsign = ir_type_sign(elts[0], gen)
            args: list[ir.Type] = []
            var_arg = False
            for e in elts[1:]:
                if isinstance(e, ast.Constant) and e.value is Ellipsis:
                    var_arg = True
                    continue
                at, _ = ir_type_sign(e, gen)
                if isinstance(at, ir.ArrayType):
                    at = ir.PointerType(at.element)   # 数组形参衰变
                if isinstance(at, ir.VoidType):
                    raise ValueError(
                        'invalid t.CFunc parameter type')
                args.append(at)
            set_base(ir.PointerType(
                ir.FunctionType(ret, args, var_arg=var_arg)), rsign)
            continue
        # t.CPtr[T] -> T*；t.CArray[T] -> T*（C 形参 decay 语义）；
        # t.CArrayN[T, N] -> [N x T]
        if _is_t_sub(p, ('CPtr', 'CArray', 'CArrayN')):
            name = p.value.attr
            sl = p.slice
            if name == 'CArrayN':
                if not (isinstance(sl, ast.Tuple) and len(sl.elts) == 2):
                    raise ValueError('t.CArrayN needs [T, N]')
                inner, isign = ir_type_sign(sl.elts[0], gen)
                if isinstance(inner, ir.VoidType):
                    raise ValueError('array of void')
                cnt = _count_const(sl.elts[1], gen)
                if cnt <= 0:
                    raise ValueError('array size must be positive')
                set_base(ir.ArrayType(inner, cnt), isign)
            else:
                inner, isign = ir_type_sign(sl, gen)
                # void* 目标 LLVM 用 i8*
                pointee = (ir.IntType(8)
                           if isinstance(inner, ir.VoidType) else inner)
                set_base(ir.PointerType(pointee), isign)
            continue
        # list[T] -> T*；list[T, N] -> [N x T]
        # （Python 注解风格的 C 数组别名，对标 t.CArray[T] /
        # t.CArrayN[T, N]；list[T,] 单元素元组按 list[T] 处理）
        if (isinstance(p, ast.Subscript)
                and isinstance(p.value, ast.Name)
                and p.value.id == 'list'):
            sl = p.slice
            elts = (list(sl.elts) if isinstance(sl, ast.Tuple)
                    else [sl])
            if len(elts) == 2:
                inner, isign = ir_type_sign(elts[0], gen)
                if isinstance(inner, ir.VoidType):
                    raise ValueError('array of void')
                cnt = _count_const(elts[1], gen)
                if cnt <= 0:
                    raise ValueError('array size must be positive')
                set_base(ir.ArrayType(inner, cnt), isign)
            elif len(elts) == 1:
                inner, isign = ir_type_sign(elts[0], gen)
                # void* 目标 LLVM 用 i8*
                pointee = (ir.IntType(8)
                           if isinstance(inner, ir.VoidType) else inner)
                set_base(ir.PointerType(pointee), isign)
            else:
                raise ValueError('list[] takes [T] or [T, N]')
            continue
        if _is_c_const(p):
            # const 限定词在指针/数组目标上无类型效果（quals 应已
            # 被 split_quals 剥掉；嵌套 slice 内递归到达时透明处理）
            if isinstance(p, ast.Subscript):
                inner, isign = ir_type_sign(p.slice, gen)
                set_base(inner, isign)
            # 裸 c.Const：直接跳过
            continue
        if isinstance(p, ast.Name) and p.id in PY_ALIASES:
            # int / float 内建别名 -> CInt32 / CFloat
            set_base(*PY_ALIASES[p.id])
            continue
        if (isinstance(p, ast.Attribute)
                and isinstance(p.value, ast.Name)
                and p.value.id == 'builtin'
                and p.attr == 'va_list'):
            # builtin.va_list -> i8*（i386 cdecl 变参游标，
            # 等价裸 t.CPtr）
            set_base(ir.IntType(8), False)
            n_ptr += 1
            continue
        if _is_t_sub(p, ('CConst',)) or (
                isinstance(p, ast.Attribute)
                and isinstance(p.value, ast.Name) and p.value.id == 't'
                and p.attr == 'CConst'):
            raise ValueError('t.CConst was renamed to c.Const')
        if not (isinstance(p, ast.Attribute)
                and isinstance(p.value, ast.Name) and p.value.id == 't'):
            raise ValueError(f'unsupported type expr: {ast.dump(p)}')
        name = p.attr
        if name in SCALARS:
            set_base(SCALARS[name], name.startswith('CU'))
        elif name == 'CPtr':
            n_ptr += 1
        elif name == 'CCharPtr':
            # char* 别名 = t.CChar | t.CPtr（i8*）；可继续叠 CPtr -> char**
            set_base(ir.IntType(8), False)
            n_ptr += 1
        elif name in ('CArray', 'CArrayN', 'CFunc'):
            raise ValueError(
                f't.{name} needs a type subscript '
                f'(t.{name}[T] / t.{name}[T, N])')
        elif name == 'CVoid':
            if base is not None or void_base:
                raise ValueError('type expr has multiple base types')
            void_base = True
        else:
            raise ValueError(f't.{name} not supported yet')

    if base is None:
        # 无基类型：t.CPtr 裸用或 t.CVoid 基底都表示 void*（LLVM i8*）
        base = ir.IntType(8)
    ty = base
    for _ in range(n_ptr):
        ty = ir.PointerType(ty)
    return ty, sign


def ir_type(ann: ast.expr | None, gen=None) -> ir.Type:
    return ir_type_sign(ann, gen)[0]


def type_label(ann: ast.expr | None) -> str | None:
    # 注解 -> DWARF 类型名（剥离 c.Static/Volatile 等 quals 后
    # 取源码文本，如 't.CInt8'、't.CPtr | t.CUInt8'）。失败返回 None。
    try:
        ann, _ = split_quals(ann)
        return ast.unparse(ann) if ann is not None else None
    except Exception:
        return None
