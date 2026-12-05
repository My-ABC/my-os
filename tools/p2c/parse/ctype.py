import ast

SCALAR_TYPES = {
    'CInt8': 'int8_t',   'CInt16': 'int16_t',
    'CInt32': 'int32_t', 'CInt64': 'int64_t',
    'CUInt8': 'uint8_t',  'CUInt16': 'uint16_t',
    'CUInt32': 'uint32_t', 'CUInt64': 'uint64_t',
    'CChar': 'char',     'CShort': 'short',
    'CInt': 'int',       'CLong': 'long',
    'CLongLong': 'long long',
    'CUChar': 'unsigned char',   'CUShort': 'unsigned short',
    'CUInt': 'unsigned int',     'CULong': 'unsigned long',
    'CULongLong': 'unsigned long long',
    'CFloat': 'float',   'CDouble': 'double',
}


def c_type(ann: ast.expr | None) -> str:
    # t.CXxx | t.CPtr | t.CArrayN[N] -> C 类型名
    # | 链顺序 = C 声明派生顺序：修饰符从右往左作用于基类型。
    # 例：t.CInt8 | t.CPtr | t.CArrayN[10] -> int8_t(*)[10]
    #     t.CInt8 | t.CArrayN[10] | t.CPtr -> int8_t*[10]
    if ann is None:
        return 'void'

    parts: list[ast.expr] = []

    def flat(n: ast.expr) -> None:
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr):
            flat(n.left)
            flat(n.right)
        else:
            parts.append(n)

    flat(ann)

    base: str | None = None
    mods: list[str] = []          # '*' / '[N]' / '[]'，按 | 链顺序
    for p in parts:
        # t.CArrayN[N] / t.CArray[N] -> [N]
        if isinstance(p, ast.Subscript):
            v = p.value
            if not (isinstance(v, ast.Attribute)
                    and isinstance(v.value, ast.Name) and v.value.id == 't'
                    and v.attr in ('CArray', 'CArrayN')):
                raise ValueError(f'unsupported subscript type: {ast.dump(p)}')
            mods.append(f'[{ast.unparse(p.slice)}]')
            continue
        if not (isinstance(p, ast.Attribute)
                and isinstance(p.value, ast.Name) and p.value.id == 't'):
            raise ValueError(f'unsupported type expr: {ast.dump(p)}')
        name = p.attr
        if name in SCALAR_TYPES:
            if base is not None:
                raise ValueError('type expr has multiple base types')
            base = SCALAR_TYPES[name]
        elif name == 'CPtr':
            mods.append('*')
        elif name == 'CArray':
            mods.append('[]')
        elif name == 'CArrayN':
            raise ValueError('t.CArrayN requires [N]')
        else:
            raise ValueError(f't.{name} not supported yet')

    if base is None:
        raise ValueError('type expr has no base type')

    # 修饰符从右往左作用：右端先贴基类型
    t = base
    for m in reversed(mods):
        if m == '*':
            if '[' in t:
                # 指向数组须加括号：int8_t[10] -> int8_t(*)[10]
                i = t.index('[')
                t = t[:i] + '(*)' + t[i:]
            else:
                t += '*'
        else:
            t += m
    return t
