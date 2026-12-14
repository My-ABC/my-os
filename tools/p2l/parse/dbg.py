# p2l DWARF 调试信息（-g）：DI metadata + !dbg 指令注解。
# llvmlite 0.42 的 add_debug_info/set_metadata 直接产出 LLVM 调试
# 元数据；llvm-as/llc 需要模块带 "Debug Info Version" flag 才不会
# 丢弃元数据（finish() 负责）。
import ast
import os
from llvmlite import ir

from parse import ctype

I32 = ir.IntType(32)

_INT_TYPES = {
    # (位宽, 无符号?) -> (C 名, DW_ATE encoding)
    (1, False): ('bool', 'DW_ATE_boolean'),
    (8, False): ('signed char', 'DW_ATE_signed_char'),
    (8, True): ('unsigned char', 'DW_ATE_unsigned_char'),
    (16, False): ('short', 'DW_ATE_signed'),
    (16, True): ('unsigned short', 'DW_ATE_unsigned'),
    (32, False): ('int', 'DW_ATE_signed'),
    (32, True): ('unsigned int', 'DW_ATE_unsigned'),
    (64, False): ('long long', 'DW_ATE_signed'),
    (64, True): ('unsigned long long', 'DW_ATE_unsigned'),
}


def _is_define_ann(ann: ast.expr) -> bool:
    return (isinstance(ann, ast.Attribute) and ann.attr == 'Define'
            and isinstance(ann.value, ast.Name) and ann.value.id == 'c')


class DebugInfo:
    """每模块一个：DIFile/DICompileUnit + 类型/位置/变量/subprogram 缓存。"""

    def __init__(self, gen):
        self.gen = gen
        self.module = gen.module
        self.cu = None
        self.file = None
        self.scope_sp = None              # 当前函数的 DISubprogram
        self.block_stack: list = []       # 词法块栈（DILexicalBlock）
        self._types: dict = {}
        self._locs: dict = {}
        self._dbgdecl = None              # llvm.dbg.declare 的 ir.Function
        self._gve: dict = {}              # 全局名 -> DIGlobalVariableExpression

    # ---------- 元数据构造 ----------

    def _di(self, kind: str, ops: dict, distinct: bool = False):
        return self.module.add_debug_info(kind, ops, is_distinct=distinct)

    def di_type(self, ty: ir.Type, sign: bool = False,
                name: str | None = None):
        # name：p2l 注解名（t.CInt8 等），缺省回退 C 类型名
        key = (str(ty), bool(sign), name)
        hit = self._types.get(key)
        if hit is not None:
            return hit
        if isinstance(ty, ir.IntType):
            cname, enc = _INT_TYPES.get(
                (ty.width, sign), (f'int{ty.width}', 'DW_ATE_signed'))
            t = self._di('DIBasicType', {
                'name': name or cname, 'size': ty.width,
                'encoding': ir.DIToken(enc)})
        elif isinstance(ty, ir.FloatType):
            t = self._di('DIBasicType', {
                'name': name or 'float', 'size': 32,
                'encoding': ir.DIToken('DW_ATE_float')})
        elif isinstance(ty, ir.DoubleType):
            t = self._di('DIBasicType', {
                'name': name or 'double', 'size': 64,
                'encoding': ir.DIToken('DW_ATE_float')})
        elif isinstance(ty, ir.PointerType):
            ops = {
                'tag': ir.DIToken('DW_TAG_pointer_type'),
                'baseType': self.di_type(ty.pointee), 'size': 32}
            if name:
                ops['name'] = name
            t = self._di('DIDerivedType', ops)
        elif isinstance(ty, ir.ArrayType):
            # [N x T] -> DW_TAG_array_type + DISubrange；
            # 注解名经 DW_TAG_typedef 包一层，gdb ptype 才显示
            # t.CArrayN[...] 而非展开的 int [N]
            try:
                from parse import expr as _expr
                esize = _expr._type_size(ty.element)
            except Exception:
                esize = 0
            arr = self._di('DICompositeType', {
                'tag': ir.DIToken('DW_TAG_array_type'),
                'baseType': self.di_type(ty.element, sign),
                'size': esize * ty.count,
                'elements': [self._di('DISubrange', {
                    'count': ty.count})]})
            if name:
                t = self._di('DIDerivedType', {
                    'tag': ir.DIToken('DW_TAG_typedef'),
                    'name': name, 'baseType': arr})
            else:
                t = arr
        elif isinstance(ty, ir.VoidType):
            t = self._di('DIBasicType', {'name': name or 'void', 'size': 0})
        else:
            t = self._di('DIBasicType', {'name': name or str(ty), 'size': 0})
        self._types[key] = t
        return t

    def expr_di(self):
        # 空 DIExpression：变量位置 = alloca/global 本体
        return self._di('DIExpression', {})

    # ---------- 模块级 ----------

    def begin_module(self, tree: ast.Module) -> None:
        path = os.path.abspath(self.gen.cur_file or '<input>')
        self.file = self._di('DIFile', {
            'filename': os.path.basename(path),
            'directory': os.path.dirname(path)})
        ops = {
            'language': ir.DIToken('DW_LANG_C99'), 'file': self.file,
            'producer': 'p2l', 'isOptimized': False, 'runtimeVersion': 0,
            'emissionKind': ir.DIToken('FullDebug'),
            'splitDebugInlining': False,
            'nameTableKind': ir.DIToken('None'),
        }
        gvs = self._scan_globals(tree)
        if gvs:
            ops['globals'] = gvs
        mfile = self._scan_macros(tree)
        if mfile is not None:
            # CU.macros 是 DIMacroFile 的元组（验证器要求 MDTuple）
            ops['macros'] = [mfile]
        self.cu = self._di('DICompileUnit', ops, distinct=True)

    def _scan_globals(self, tree: ast.Module) -> list:
        # 预扫描模块级 AnnAssign 全局 -> CU 的 globals 列表。
        # DIGlobalVariable 不含 scope（验证器允许缺省），因此可以在
        # CU 创建前先生成元数据，避开 CU<->GV 的循环依赖。
        gvs = []
        for stmt in tree.body:
            if not (isinstance(stmt, ast.AnnAssign)
                    and isinstance(stmt.target, ast.Name)):
                continue
            if _is_define_ann(stmt.annotation):
                continue
            try:
                ann, quals = ctype.split_quals(stmt.annotation)
                ty, sign = ctype.ir_type_sign(ann, self.gen)
                label = ctype.type_label(stmt.annotation)
            except Exception:
                continue   # 非法注解由 declare 正常报错，这里跳过
            gv = self._di('DIGlobalVariable', {
                'name': stmt.target.id, 'file': self.file,
                'line': stmt.lineno,
                'type': self.di_type(ty, sign, label),
                'isLocal': 'Static' in quals, 'isDefinition': True},
                distinct=True)
            gve = self._di('DIGlobalVariableExpression', {
                'var': gv, 'expr': self.expr_di()})
            # 记名->GVE：GlobalVariable 创建处要把它挂到 !dbg，
            # llc 靠 Global.getDebugInfo() 建立 GV<->DIE 关联——
            # 只列在 CU globals 里不够，缺 !dbg 时 DIE 无
            # DW_AT_location，gdb 对非 external 变量报
            # <optimized out>
            self._gve[stmt.target.id] = gve
            gvs.append(gve)
        return gvs

    def global_expr(self, name: str):
        return self._gve.get(name)

    def _scan_macros(self, tree: ast.Module):
        # c.Define -> .debug_macinfo（DWARF -g3 等价物）。
        # 只收本文件的定义；from-import 的宏不重复发（.pyi 无 CU，
        # 其宏本就无处安放——v1 限制）。
        nodes = []
        for node in ast.walk(tree):
            if not (isinstance(node, ast.AnnAssign)
                    and isinstance(node.target, ast.Name)
                    and _is_define_ann(node.annotation)):
                continue
            v = node.value
            if isinstance(v, ast.Constant) and isinstance(v.value, int):
                nodes.append(self._di('DIMacro', {
                    'type': ir.DIToken('DW_MACINFO_define'),
                    'line': node.lineno, 'name': node.target.id,
                    'value': str(v.value)}))
        if not nodes:
            return None
        return self._di('DIMacroFile', {
            'type': ir.DIToken('DW_MACINFO_start_file'),
            'file': self.file, 'line': 1, 'nodes': nodes})

    def finish(self) -> None:
        # llvm-as/llc 丢弃缺 "Debug Info Version" flag 的调试元数据
        flag = self.module.add_metadata(
            [ir.Constant(I32, 2), 'Debug Info Version',
             ir.Constant(I32, 3)])
        self.module.add_named_metadata('llvm.module.flags', flag)
        self.module.add_named_metadata('llvm.dbg.cu', self.cu)

    # ---------- 函数 / 变量 / 位置 ----------

    def subprogram(self, node: ast.FunctionDef, ret_ir: ir.Type,
                   ret_sign: bool, ret_label: str | None,
                   params: list[tuple[ir.Type, bool, str | None]],
                   internal: bool = False) -> object:
        types = [self.di_type(ret_ir, ret_sign, ret_label)] + \
            [self.di_type(t, s, l) for t, s, l in params]
        st = self._di('DISubroutineType', {'types': types})
        # DW_AT_external 由 DISPFlagLocalToUnit 控制（llc 看
        # isLocalToUnit()）；多 flag 用 `|` 分隔的单字段写法
        flags = 'DISPFlagDefinition'
        if internal:
            flags = 'DISPFlagLocalToUnit | ' + flags
        sp = self._di('DISubprogram', {
            'name': node.name, 'linkageName': node.name,
            'scope': self.cu, 'unit': self.cu,
            'file': self.file, 'line': node.lineno,
            'type': st, 'isLocal': internal,
            'spFlags': ir.DIToken(flags)},
            distinct=True)
        self.scope_sp = sp
        self.block_stack = []
        return sp

    def leave_subprogram(self) -> None:
        self.scope_sp = None
        self.block_stack = []

    def push_block(self, line: int, col: int) -> None:
        # if/for/while/with 体等 {} 块 -> DILexicalBlock；嵌套时
        # 父级是内层块，否则是 DISubprogram。变量 DIE 挂到最内层
        # 块上，同名遮蔽变量（with c.scope() 里的 z）才能被 gdb
        # 按 PC 区分，否则两个 z 都落在 subprogram 作用域、gdb
        # 只认一个。
        parent = self.block_stack[-1] if self.block_stack else self.scope_sp
        self.block_stack.append(self._di('DILexicalBlock', {
            'scope': parent, 'file': self.file,
            'line': line or 0, 'column': col or 0}))

    def pop_block(self) -> None:
        if self.block_stack:
            self.block_stack.pop()

    def _scope(self):
        return self.block_stack[-1] if self.block_stack else self.scope_sp

    def location(self, line: int, col: int = 0):
        line = line or 0
        scope = self._scope()
        # scope 必须是最内层词法块：llc 按指令 DILocation.scope
        # 重建作用域树，块内指令若仍指 subprogram，块 DIE 不会
        # 生成、块内变量的 scope 引用落空（实测 llc-14 丢块）。
        key = (line, col or 0, id(scope))
        hit = self._locs.get(key)
        if hit is None:
            hit = self._di('DILocation', {
                'line': line, 'column': col or 0,
                'scope': scope, 'inlinedAt': None})
            self._locs[key] = hit
        return hit

    def declare_var(self, ptr: ir.Value, name: str, ty: ir.Type,
                    sign: bool, line: int,
                    tyname: str | None = None,
                    arg: int | None = None) -> None:
        # llvm.dbg.declare(metadata ptr, metadata var, metadata expr)
        # 位置不限——GDB 按 alloca 地址解析，不要求在 entry 块。
        # arg=1-based 序号 -> DW_TAG_formal_parameter，否则是
        # DW_TAG_variable：gdb `info args` 只认前者。
        if self._dbgdecl is None:
            fty = ir.FunctionType(
                ir.VoidType(), [ir.MetaDataType()] * 3)
            self._dbgdecl = ir.Function(
                self.module, fty, 'llvm.dbg.declare')
        ops = {
            'name': name, 'scope': self._scope(),
            'file': self.file, 'line': line or 0,
            'type': self.di_type(ty, sign, tyname)}
        if arg is not None:
            ops['arg'] = arg
        dv = self._di('DILocalVariable', ops)
        self.gen.builder.call(
            self._dbgdecl,
            [ir.MetaDataArgument(ptr), dv, self.expr_di()])


class _BuilderProxy:
    """IRBuilder 代理：每个产出 Instruction 的方法自动补 !dbg。

    行号取 gen._dbg_line（_stmt 逐语句更新）；非指令返回值
    （position_* 等）原样透传。
    """

    __slots__ = ('_inner', '_gen')

    def __init__(self, inner: ir.IRBuilder, gen):
        object.__setattr__(self, '_inner', inner)
        object.__setattr__(self, '_gen', gen)

    def __getattr__(self, key: str):
        attr = getattr(self._inner, key)
        if not callable(attr):
            return attr

        def wrapped(*args, **kwargs):
            r = attr(*args, **kwargs)
            g = self._gen
            if g.debug and isinstance(r, ir.Instruction):
                loc = g._dbg_loc()
                if loc is not None:
                    r.set_metadata('dbg', loc)
            return r
        return wrapped


def wrap_builder(inner: ir.IRBuilder, gen) -> _BuilderProxy:
    return _BuilderProxy(inner, gen)
