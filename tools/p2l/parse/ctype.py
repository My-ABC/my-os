import ast
from llvmlite import ir

# c.Static[T] / c.Extern[T] / c.Volatile[T] 注解包装：
# 剥掉外层资格注解，返回 (内层类型表达式, 资格集合)。
# 资格也可以不写下标、直接混进 | 链：t.CInt32 | c.Volatile、
# c.Static[c.Volatile | t.CUInt32] 均可（等价 c.Volatile[t.CInt32]）。
# 仅 declare/import 层使用；函数参数/返回注解不支持（由
# ir_type_sign 报 unsupported type expr）。
_QUALS = {'Static', 'Extern', 'Volatile'}


def _is_qual_attr(n: ast.expr) -> bool:
    # 裸 c.Q（无下标）：t.CInt32 | c.Volatile 中的 c.Volatile
    return (isinstance(n, ast.Attribute) and n.attr in _QUALS
            and isinstance(n.value, ast.Name) and n.value.id == 'c')


def _is_qual_sub(n: ast.expr) -> bool:
    # c.Q[...] 包装：c.Volatile[t.CInt32]
    return (isinstance(n, ast.Subscript) and _is_qual_attr(n.value))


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
            quals.add(ann.value.attr)
            ann = ann.slice
            continue
        parts = _flat_or(ann)
        qparts = [p for p in parts if _is_qual_attr(p)]
        if not qparts:
            break
        for p in qparts:
            quals.add(p.attr)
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


def ir_type_sign(ann: ast.expr | None) -> tuple[ir.Type, bool]:
    # t.CXxx | t.CPtr | ... -> (LLVM 类型, 无符号?)；指针取被指向
    # 基类型的符号。数组暂不支持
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

    parts: list[ast.expr] = []

    def flat(n: ast.expr) -> None:
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr):
            flat(n.left)
            flat(n.right)
        else:
            parts.append(n)

    flat(ann)

    base: ir.Type | None = None
    sign = False
    n_ptr = 0
    void_base = False   # t.CVoid 作为基类型 -> void*（LLVM 用 i8* 表示）
    for p in parts:
        if not (isinstance(p, ast.Attribute)
                and isinstance(p.value, ast.Name) and p.value.id == 't'):
            raise ValueError(f'unsupported type expr: {ast.dump(p)}')
        name = p.attr
        if name in SCALARS:
            if base is not None or void_base:
                raise ValueError('type expr has multiple base types')
            base = SCALARS[name]
            sign = name.startswith('CU')  # CUInt*/CUChar/CUShort/...
        elif name == 'CPtr':
            n_ptr += 1
        elif name == 'CCharPtr':
            # char* 别名 = t.CChar | t.CPtr（i8*）；可继续叠 CPtr -> char**
            if base is not None or void_base:
                raise ValueError('type expr has multiple base types')
            base = ir.IntType(8)
            n_ptr += 1
        elif name in ('CArray', 'CArrayN'):
            raise ValueError('array types not supported yet')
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


def ir_type(ann: ast.expr | None) -> ir.Type:
    return ir_type_sign(ann)[0]


def type_label(ann: ast.expr | None) -> str | None:
    # 注解 -> DWARF 类型名（剥离 c.Static/Volatile 等 quals 后
    # 取源码文本，如 't.CInt8'、't.CPtr | t.CUInt8'）。失败返回 None。
    try:
        ann, _ = split_quals(ann)
        return ast.unparse(ann) if ann is not None else None
    except Exception:
        return None
