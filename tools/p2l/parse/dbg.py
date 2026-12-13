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
        self._types: dict = {}
        self._locs: dict = {}
        self._dbgdecl = None              # llvm.dbg.declare 的 ir.Function

    # ---------- 元数据构造 ----------

    def _di(self, kind: str, ops: dict, distinct: bool = False):
        return self.module.add_debug_info(kind, ops, is_distinct=distinct)

    def di_type(self, ty: ir.Type, sign: bool = False):
        key = (str(ty), bool(sign))
        hit = self._types.get(key)
        if hit is not None:
            return hit
        if isinstance(ty, ir.IntType):
            name, enc = _INT_TYPES.get(
                (ty.width, sign), (f'int{ty.width}', 'DW_ATE_signed'))
            t = self._di('DIBasicType', {
                'name': name, 'size': ty.width,
                'encoding': ir.DIToken(enc)})
        elif isinstance(ty, ir.FloatType):
            t = self._di('DIBasicType', {
                'name': 'float', 'size': 32,
                'encoding': ir.DIToken('DW_ATE_float')})
        elif isinstance(ty, ir.DoubleType):
            t = self._di('DIBasicType', {
                'name': 'double', 'size': 64,
                'encoding': ir.DIToken('DW_ATE_float')})
        elif isinstance(ty, ir.PointerType):
            t = self._di('DIDerivedType', {
                'tag': ir.DIToken('DW_TAG_pointer_type'),
                'baseType': self.di_type(ty.pointee), 'size': 32})
        elif isinstance(ty, ir.VoidType):
            t = self._di('DIBasicType', {'name': 'void', 'size': 0})
        else:
            t = self._di('DIBasicType', {'name': str(ty), 'size': 0})
        self._types[key] = t
        return t

    def expr_di(self):
        # 空 DIExpression：变量位置 = alloca/global 本体
        return self._di('DIExpression', {})

    # ---------- 模块级 ----------

    def begin_module(self, tree: ast.Module) -> None:
        # 预扫描模块级 AnnAssign 全局 -> CU 的 globals 列表。
        # DIGlobalVariable 不含 scope（验证器允许缺省），因此可以在
        # CU 创建前先生成元数据，避开 CU<->GV 的循环依赖。
        path = os.path.abspath(self.gen.cur_file or '<input>')
        self.file = self._di('DIFile', {
            'filename': os.path.basename(path),
            'directory': os.path.dirname(path)})
        gvs = []
        for stmt in tree.body:
            if not (isinstance(stmt, ast.AnnAssign)
                    and isinstance(stmt.target, ast.Name)):
                continue
            if _is_define_ann(stmt.annotation):
                continue
            try:
                ann, quals = ctype.split_quals(stmt.annotation)
                ty, sign = ctype.ir_type_sign(ann)
            except Exception:
                continue   # 非法注解由 declare 正常报错，这里跳过
            gv = self._di('DIGlobalVariable', {
                'name': stmt.target.id, 'file': self.file,
                'line': stmt.lineno, 'type': self.di_type(ty, sign),
                'isLocal': 'Static' in quals, 'isDefinition': True},
                distinct=True)
            gvs.append(self._di('DIGlobalVariableExpression', {
                'var': gv, 'expr': self.expr_di()}))
        ops = {
            'language': ir.DIToken('DW_LANG_C99'), 'file': self.file,
            'producer': 'p2l', 'isOptimized': False, 'runtimeVersion': 0,
            'emissionKind': ir.DIToken('FullDebug'),
            'splitDebugInlining': False,
            'nameTableKind': ir.DIToken('None'),
        }
        if gvs:
            ops['globals'] = gvs
        self.cu = self._di('DICompileUnit', ops, distinct=True)

    def finish(self) -> None:
        # llvm-as/llc 丢弃缺 "Debug Info Version" flag 的调试元数据
        flag = self.module.add_metadata(
            [ir.Constant(I32, 2), 'Debug Info Version',
             ir.Constant(I32, 3)])
        self.module.add_named_metadata('llvm.module.flags', flag)
        self.module.add_named_metadata('llvm.dbg.cu', self.cu)

    # ---------- 函数 / 变量 / 位置 ----------

    def subprogram(self, node: ast.FunctionDef, ret_ir: ir.Type,
                   ret_sign: bool,
                   params: list[tuple[ir.Type, bool]]) -> object:
        types = [self.di_type(ret_ir, ret_sign)] + \
            [self.di_type(t, s) for t, s in params]
        st = self._di('DISubroutineType', {'types': types})
        sp = self._di('DISubprogram', {
            'name': node.name, 'linkageName': node.name,
            'scope': self.cu, 'unit': self.cu,
            'file': self.file, 'line': node.lineno,
            'type': st, 'spFlags': ir.DIToken('DISPFlagDefinition')},
            distinct=True)
        self.scope_sp = sp
        return sp

    def leave_subprogram(self) -> None:
        self.scope_sp = None

    def location(self, line: int):
        line = line or 0
        hit = self._locs.get(line)
        if hit is None:
            hit = self._di('DILocation', {
                'line': line, 'column': 0,
                'scope': self.scope_sp, 'inlinedAt': None})
            self._locs[line] = hit
        return hit

    def declare_var(self, ptr: ir.Value, name: str, ty: ir.Type,
                    sign: bool, line: int) -> None:
        # llvm.dbg.declare(metadata ptr, metadata var, metadata expr)
        # 位置不限——GDB 按 alloca 地址解析，不要求在 entry 块
        if self._dbgdecl is None:
            fty = ir.FunctionType(
                ir.VoidType(), [ir.MetaDataType()] * 3)
            self._dbgdecl = ir.Function(
                self.module, fty, 'llvm.dbg.declare')
        dv = self._di('DILocalVariable', {
            'name': name, 'scope': self.scope_sp,
            'file': self.file, 'line': line or 0,
            'type': self.di_type(ty, sign)})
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
