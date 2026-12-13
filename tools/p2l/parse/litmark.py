import ast


def mark(tree: ast.AST, source: str) -> None:
    # 给单引号字符串字面量的 Constant 节点打 _p2l_char 标记：
    # 'x' -> char（i32 常量，C 语义）；"x" 仍是 i8* 字符串。
    # ast 的 col_offset/end_col_offset 是行内 UTF-8 字节偏移，
    # 直接切源码行首字符判断引号风格（AST 不保留引号信息）。
    lines = source.splitlines(keepends=True)

    def raw(node: ast.Constant) -> bytes:
        if not (0 < node.lineno <= len(lines)):
            return b''
        return lines[node.lineno - 1].encode('utf-8')[
            node.col_offset:node.end_col_offset]

    for node in ast.walk(tree):
        if (isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and not getattr(node, '_p2l_char', False)
                and raw(node).startswith(b"'")):
            node._p2l_char = True
