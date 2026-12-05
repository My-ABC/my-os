import ast

C_ESCAPES = {'\\': '\\\\', '"': '\\"', '\n': '\\n', '\t': '\\t',
             '\r': '\\r', '\0': '\\0', '\a': '\a', '\b': '\b',
             '\f': '\f', '\v': '\v'}


def c_string(s: str) -> str:
    out = []
    for ch in s:
        if ch in C_ESCAPES:
            out.append(C_ESCAPES[ch])
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append('\\%03o' % ord(ch))
        else:
            out.append(ch)
    return '"' + ''.join(out) + '"'


def render(node: ast.Constant) -> str:
    v = node.value
    if v is True:
        return 'true'
    if v is False:
        return 'false'
    if v is None:
        return 'NULL'
    if isinstance(v, str):
        return c_string(v)
    if isinstance(v, (int, float)):
        return str(v)
    raise ValueError(f'unsupported constant: {ast.dump(node)}')
