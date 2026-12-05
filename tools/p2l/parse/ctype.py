import ast
from llvmlite import ir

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
    for p in parts:
        if not (isinstance(p, ast.Attribute)
                and isinstance(p.value, ast.Name) and p.value.id == 't'):
            raise ValueError(f'unsupported type expr: {ast.dump(p)}')
        name = p.attr
        if name in SCALARS:
            if base is not None:
                raise ValueError('type expr has multiple base types')
            base = SCALARS[name]
            sign = name.startswith('CU')  # CUInt*/CUChar/CUShort/...
        elif name == 'CPtr':
            n_ptr += 1
        elif name in ('CArray', 'CArrayN'):
            raise ValueError('array types not supported yet')
        else:
            raise ValueError(f't.{name} not supported yet')

    if base is None:
        raise ValueError('type expr has no base type')
    ty = base
    for _ in range(n_ptr):
        ty = ir.PointerType(ty)
    return ty, sign


def ir_type(ann: ast.expr | None) -> ir.Type:
    return ir_type_sign(ann)[0]
