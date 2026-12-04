import ast
import writer

SCALAR_TYPES = {
    'CInt8': 'int8_t',   'CInt16': 'int16_t',
    'CInt32': 'int32_t', 'CInt64': 'int64_t',
    'CUInt8': 'uint8_t',  'CUInt16': 'uint16_t',
    'CUInt32': 'uint32_t', 'CUInt64': 'uint64_t',
    'CFloat': 'float',   'CDouble': 'double',
}

class GeneratorC(ast.NodeVisitor):
    def __init__(self):
        self.c_code = ""
        self.writer = writer.Writer()
        self.imports = set()   # import xxx 记录的模块名（含 as 别名）

    def update(self):
        self.c_code = self.writer.get # 不能加括号，get是property

    def get(self):
        self.update()
        return self.c_code

    # ---- 类型注解解析：t.CXxx | t.CPtr | ... ----
    # | 链从左到右收集操作数；右操作数先作用于基类型（C 声明序）。
    # 当前支持：标量基类型 + CPtr；CArray/CArrayN/Subscript 暂不支持。
    def resolve_type(self, ann):
        if ann is None:
            return 'void'

        parts = []
        def flat(n):
            if isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr):
                flat(n.left)
                flat(n.right)
            else:
                parts.append(n)
        flat(ann)

        base = None
        mods = []
        for p in parts:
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
        return t

    def visit_FunctionDef(self, node):
        a = node.args
        if (a.posonlyargs or a.args or a.kwonlyargs
                or a.vararg or a.kwarg or a.defaults or a.kw_defaults):
            raise ValueError(f'{node.name}: parameters not supported yet')

        ret = self.resolve_type(node.returns)
        self.writer.writeln(f'{ret} {node.name}(void) {{')
        with self.writer.indent():
            for stmt in node.body:
                self.visit(stmt)
        self.writer.writeln('}')
        return self

    def visit_Module(self, node):
        # 先扫顶层 import：收集模块名 + 产出 #include（t 是 p2c 内部类型模块，不输出）
        n_inc = 0
        for stmt in node.body:
            if isinstance(stmt, ast.Import):
                for a in stmt.names:
                    name = a.asname or a.name
                    self.imports.add(name)
                    if name != 't':
                        self.writer.writeln(f'#include <{name}.h>')
                        n_inc += 1
        if n_inc:
            self.writer.writeln()
        for stmt in node.body:
            self.visit(stmt)
        return self

    def visit_Import(self, node):
        for a in node.names:
            self.imports.add(a.asname or a.name)
        return self

    C_ESCAPES = {'\\': '\\\\', '"': '\\"', '\n': '\\n', '\t': '\\t',
                 '\r': '\\r', '\0': '\\0', '\a': '\\a', '\b': '\\b',
                 '\f': '\\f', '\v': '\\v'}

    def c_string(self, s):
        out = []
        for ch in s:
            if ch in self.C_ESCAPES:
                out.append(self.C_ESCAPES[ch])
            elif ord(ch) < 0x20 or ord(ch) == 0x7F:
                out.append('\\%03o' % ord(ch))   # 定长八进制，避免 \x 贪婪
            else:
                out.append(ch)
        return '"' + ''.join(out) + '"'

    # ---- 表达式 → C 字符串 ----
    def expr_str(self, node):
        if isinstance(node, ast.Constant):
            v = node.value
            if isinstance(v, str):
                return self.c_string(v)
            if v is True:
                return 'true'
            if v is False:
                return 'false'
            if v is None or v is Ellipsis:
                raise ValueError('unsupported constant in expr')
            return str(v)
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            inner = self.expr_str(node.operand)
            return ('-' if isinstance(node.op, ast.USub) else '+') + inner
        if isinstance(node, ast.Call):
            return self.call_str(node)
        raise ValueError(f'unsupported expr: {ast.dump(node)}')

    def visit_Return(self, node):
        if node.value is None:
            self.writer.writeln('return;')
        else:
            self.writer.writeln(f'return {self.expr_str(node.value)};')
        return self

    # ---- 调用 ----
    # func 形态：Name -> "f"；Attribute(mod.fn) 且 mod ∈ imports -> "fn"
    def func_name(self, func):
        if isinstance(func, ast.Name):
            return func.id
        if (isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id in self.imports):
            return func.attr
        raise ValueError(f'unsupported call target: {ast.dump(func)}')

    def call_str(self, node):
        if node.keywords:
            raise ValueError('keyword arguments not supported yet')
        name = self.func_name(node.func)
        args = ', '.join(self.expr_str(a) for a in node.args)
        return f'{name}({args})'

    def visit_Expr(self, node):
        v = node.value
        if isinstance(v, ast.Constant) and v.value is Ellipsis:
            return self                      # ... 占位体，跳过
        if isinstance(v, ast.Call):
            self.writer.writeln(self.call_str(v) + ';')
            return self
        raise ValueError(f'unsupported expr statement: {ast.dump(v)}')

