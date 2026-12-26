# python version >= 3.12
import ast
import re
from llvmlite import ir

from parse import (assign, declare, define_, expr, exprstmt, for_,
                   functiondef, if_, import_, importfrom, label, match_,
                   module, return_, while_, with_)

I32 = ir.IntType(32)


class GeneratorLLVM(ast.NodeVisitor):
    """AST -> LLVM IR（llvmlite）。状态与分发在此，节点逻辑在 parse/。"""

    def __init__(self):
        self.module = ir.Module()
        self.module.triple = 'i386-unknown-unknown'
        # i386 SysV datalayout（与 llc 默认输出一致）
        self.module.data_layout = \
            'e-m:e-p:32:32-f64:32:64-i64:64-i128:128-n8:16:32-S128'
        self.imports: set[str] = set()
        self.src_dir: str = '.'                     # from-import 模块解析根（本文件目录）
        self.root_dir: str = ''                     # 项目根（绝对导入兜底，build.py 设置）
        self.stub_dirs: list[str] = []              # .pyi 存根搜索目录（对标 include/，--include）
        self.cur_file: str = ''                     # 当前编译文件（star-import 排除自身）
        self.deps: set[str] = set()                 # 解析到的本地模块文件（构建依赖图用）
        self.macros: dict[str, int] = {}             # c.Define 整型常量
        self.funcs: dict[str, ir.Function] = {}      # 本文件定义的函数
        self.imported_funcs: dict[str, ir.Function] = {}  # from-import 的 typed extern
        self.sym_funcs: dict[str, ir.Function] = {}   # LLVM 符号名 -> extern declare（别名去重）
        # import m [as x] 的限定名导出：'x.f' -> declare @"f" 等
        self.qual_funcs: dict[str, ir.Function] = {}
        self.qual_globals: dict[str, ir.GlobalVariable] = {}
        self.qual_signs: dict[str, bool] = {}
        self.qual_macros: dict[str, int] = {}
        self.qual_mods: set[str] = set()   # 已解析本地文件的模块绑定名
        self.func_params: dict[str, list[str]] = {}  # 函数形参名（kwargs 用）
        self.imported_names: dict[str, str] = {}     # from-import 绑定的裸名 -> 来源模块
        self.ext: dict[str, ir.Function] = {}        # 外部声明（vararg）
        self.va_intr: dict[str, ir.Function] = {}    # llvm.va_* intrinsic 声明
        self.vars: list[dict[str, ir.Value]] = [{}]  # 作用域栈，值为 alloca/global 指针
        self.signs: list[dict[str, bool]] = [{}]     # 与 vars 平行：变量是否无符号
        self.vtypes: list[dict[str, ir.Type]] = [{}] # 与 vars 平行：声明的 LLVM 类型
        self.consts: list[set[str]] = [set()]        # 与 vars 平行：const 变量名
        self.labels: dict[str, ir.Block] = {}        # 当前函数标签 -> 基本块
        self._dbg_pushed: list[bool] = [False]       # 与 vars 平行：本层是否推了 DILexicalBlock
        self.vsign: dict[int, bool] = {}             # id(value) -> 无符号?（表达式传播）
        self.func_sign: dict[str, bool] = {}         # 函数返回值是否无符号
        self.builder: ir.IRBuilder | None = None
        self.in_func = False
        self.cur_func: str = ''                    # 当前函数名（va_start last 检查用）
        self.ret_ty = I32
        self.ret_void = False
        self._str_id = 0
        self.loops: list[tuple[ir.Block, ir.Block]] = []  # (continue, break)
        self.breaks: list[ir.Block] = []   # break 目标栈（循环/ switch 共用）
        self.for_targets: list[str] = []   # 外层 for 循环变量名（嵌套警告）
        self.volatiles: set[str] = set()   # LLVM 符号名：load/store 加 volatile
        self.debug = False                 # -g：生成 DWARF 调试信息
        self._dbg = None                   # dbg.DebugInfo（lazy）
        self._dbg_line = 0                 # 当前语句行号（_stmt 更新）
        self._dbg_col = 0                  # 当前语句列号（1-based，_stmt 更新）

    def get(self) -> str:
        if self.debug and self._dbg is not None:
            self._dbg.finish()
        # llvmlite 对 void 返回发射裸 `ret`（带 !dbg 时为 `ret, !dbg !N`），
        # LLVM 汇编语法要求 `ret void`
        text = re.sub(r'(?m)^(\s*)ret(?=\s*,|\s*$)',
                      r'\1ret void', str(self.module))
        # llvmlite 的 LoadInstr/StoreInstr 不支持 volatile 标志，
        # 在文本层给指向 volatile 符号的访存补 `volatile` 关键字。
        # 仅匹配指针操作数为符号本体的直接访存；经指针/GEP 的访问
        # 不携带 volatile（v1 限制，见 tips.md）。
        for name in self.volatiles:
            ref = r'[@%]"?' + re.escape(name) + r'"?'
            # 尾部可带 `, !dbg !N`（-g 时访存行都有调试标注）
            text = re.sub(
                r'(?m)\b(load|store)(?=[^\n]*\* ' + ref +
                r'(?:\s*,\s*!dbg\s+!\d+)?\s*$)',
                r'\1 volatile', text)
        return text

    def _dbg_loc(self):
        # 当前语句行号 -> DILocation；模块级/无 debug 时返回 None
        d = self._dbg
        if d is None or d.scope_sp is None or not self._dbg_line:
            return None
        return d.location(self._dbg_line, self._dbg_col)

    def _stmt(self, node: ast.stmt) -> None:
        self._dbg_line = getattr(node, 'lineno', self._dbg_line)
        # ast col_offset 是 0-based UTF-8 字节偏移；DWARF 列号 1-based
        self._dbg_col = getattr(node, 'col_offset', 0) + 1
        # Ellipsis 占位跳过，其余交给 visit 分发
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) \
                and node.value.value is Ellipsis:
            return
        # 当前块已终止（return/break/continue/双分支 if 后）则后续
        # 语句是死代码，跳过——避免在终止指令后追加指令产生坏 IR。
        # 仅函数内生效：模块级语句（如下一个函数定义）不受上一
        # 个函数 return 的影响。
        if (self.in_func and self.builder is not None
                and self.builder.block is not None
                and self.builder.block.is_terminated
                and not label.is_label_stmt(node)):
            return
        self.visit(node)

    # ---------- 作用域 / 符号跟踪 ----------

    def enter_scope(self, line: int = 0, col: int = 0,
                    dbg_block: bool = True) -> None:
        self.vars.append({})
        self.signs.append({})
        self.vtypes.append({})
        self.consts.append(set())
        pushed = False
        d = self._dbg
        if (dbg_block and self.debug and d is not None
                and d.scope_sp is not None):
            # {} 块 -> DILexicalBlock，让同名遮蔽变量的 DIE 落在
            # 各自词法作用域，gdb 按 PC 区分。函数体本身不算块
            # （functiondef 传 dbg_block=False，变量直接挂
            # DISubprogram，与 clang 一致）。
            d.push_block(line, col)
            pushed = True
        self._dbg_pushed.append(pushed)

    def leave_scope(self) -> None:
        self.vars.pop()
        self.signs.pop()
        self.vtypes.pop()
        self.consts.pop()
        if self._dbg_pushed.pop() and self._dbg is not None:
            self._dbg.pop_block()

    def mark(self, v: ir.Value | None, sign: bool) -> None:
        if v is not None:
            self.vsign[id(v)] = bool(sign)

    def sign_of(self, v: ir.Value) -> bool:
        return self.vsign.get(id(v), False)

    def name_sign(self, name: str) -> bool:
        for s in reversed(self.signs):
            if name in s:
                return s[name]
        return False

    # ---------- const 写保护 ----------

    def const_name(self, name: str) -> bool:
        # 名字解析到的最内层作用域是否 const（与 _lookup 同规则）
        for i in range(len(self.vars) - 1, -1, -1):
            if name in self.vars[i]:
                return name in self.consts[i]
        return False

    def check_writable_name(self, name: str) -> None:
        if self.const_name(name):
            raise ValueError(f'cannot assign to const variable: {name}')

    @staticmethod
    def _const_global(ptr: ir.Value) -> ir.GlobalVariable | None:
        # 解 GEP 链找底层 const 全局（ktab[0] = x 也要拦）
        while getattr(ptr, 'opname', '') == 'getelementptr':
            ptr = ptr.pointer
        return ptr if isinstance(ptr, ir.GlobalVariable) \
            and ptr.global_constant else None

    def check_writable_ptr(self, ptr: ir.Value) -> None:
        g = self._const_global(ptr)
        if g is not None:
            raise ValueError(f"cannot assign to const global: '{g.name}'")

    def check_writable_target(self, node: ast.expr, ptr: ir.Value) -> None:
        # 赋值/自增目标：Name 查 consts 作用域，Subscript 查基名，
        # 指针再查 const 全局（m.g / ktab[i] 路径）
        if isinstance(node, ast.Name):
            self.check_writable_name(node.id)
        elif isinstance(node, ast.Subscript) \
                and isinstance(node.value, ast.Name):
            self.check_writable_name(node.value.id)
        self.check_writable_ptr(ptr)

    # ---------- 变量存取 ----------

    def _lookup(self, name: str) -> ir.Value:
        for scope in reversed(self.vars):
            if name in scope:
                return scope[name]
        raise ValueError(f'undeclared variable: {name}')

    def _store_name(self, name: str, val: ir.Value) -> None:
        assert self.builder is not None
        ptr = self._lookup(name)
        self.check_writable_name(name)
        self.check_writable_ptr(ptr)
        elem_ty = ptr.type.pointee
        self.builder.store(self.coerce(val, elem_ty), ptr)

    def lvalue_ptr(self, node: ast.expr) -> ir.Value:
        # lvalue -> 指向元素的指针
        assert self.builder is not None
        if isinstance(node, ast.Name):
            return self._lookup(node.id)
        if isinstance(node, ast.Subscript):
            base = expr.emit(node.value, self)
            if not isinstance(base.type, ir.PointerType):
                raise ValueError('subscript of non-pointer')
            idx = self.coerce(expr.emit(node.slice, self), I32)
            ptr = self.builder.gep(base, [idx])
            self.mark(ptr, self.sign_of(base))
            return ptr
        if isinstance(node, ast.Attribute):
            # m.g / a.b.g = v：模块限定全局变量可写
            path = expr._qual_path(node, self)
            if path is not None:
                g = self.qual_globals.get(path)
                if g is not None:
                    return g
                pre = expr._mod_prefix(path, self)
                if pre is not None:
                    raise ValueError(
                        f"module '{pre}' has no name "
                        f"'{path[len(pre) + 1:]}'")
        raise ValueError(f'unsupported lvalue: {ast.dump(node)}')

    # ---------- 类型转换 ----------

    def coerce(self, v: ir.Value, ty: ir.Type) -> ir.Value:
        if v.type == ty:
            return v
        if isinstance(v, ir.Constant) and isinstance(v.type, ir.IntType) \
                and isinstance(ty, ir.IntType):
            return ir.Constant(ty, v.constant)
        assert self.builder is not None
        if isinstance(v.type, ir.PointerType) and isinstance(ty, ir.PointerType):
            # C 语义：任意对象指针 <-> void* 等指针互转（bitcast）
            return self.builder.bitcast(v, ty)
        if isinstance(v.type, ir.IntType) and isinstance(ty, ir.PointerType):
            return self.builder.inttoptr(v, ty)
        if isinstance(v.type, ir.PointerType) and isinstance(ty, ir.IntType):
            return self.builder.ptrtoint(v, ty)
        if isinstance(v.type, ir.IntType) and isinstance(ty, ir.IntType):
            if v.type.width < ty.width:
                # C 语义：无符号源 zext，有符号源 sext（与目标符号无关）
                return (self.builder.zext(v, ty) if self.sign_of(v)
                        else self.builder.sext(v, ty))
            return self.builder.trunc(v, ty)
        if isinstance(v.type, ir.IntType) and isinstance(ty, (ir.FloatType, ir.DoubleType)):
            return self.builder.sitofp(v, ty)
        if isinstance(v.type, (ir.FloatType, ir.DoubleType)) and isinstance(ty, ir.IntType):
            return self.builder.fptosi(v, ty)
        raise ValueError(f'cannot coerce {v.type} to {ty}')

    # ---------- 分发 ----------

    def visit_Module(self, node: ast.Module) -> 'GeneratorLLVM':
        return module.visit(node, self)

    def visit_Import(self, node: ast.Import) -> 'GeneratorLLVM':
        return import_.visit(node, self)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> 'GeneratorLLVM':
        return importfrom.visit(node, self)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> 'GeneratorLLVM':
        return functiondef.visit(node, self)

    def visit_Return(self, node: ast.Return) -> 'GeneratorLLVM':
        return return_.visit(node, self)

    def visit_Expr(self, node: ast.Expr) -> 'GeneratorLLVM':
        return exprstmt.visit(node, self)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> 'GeneratorLLVM':
        ann = node.annotation
        if isinstance(ann, ast.Attribute) and ann.attr == 'Define':
            return define_.visit(node, self)
        return declare.visit(node, self)

    def visit_Assign(self, node: ast.Assign) -> 'GeneratorLLVM':
        return assign.visit(node, self)

    def visit_AugAssign(self, node: ast.AugAssign) -> 'GeneratorLLVM':
        return assign.visit_augassign(node, self)

    def visit_If(self, node: ast.If) -> 'GeneratorLLVM':
        return if_.visit(node, self)

    def visit_While(self, node: ast.While) -> 'GeneratorLLVM':
        return while_.visit(node, self)

    def visit_For(self, node: ast.For) -> 'GeneratorLLVM':
        return for_.visit(node, self)

    def visit_Match(self, node: ast.Match) -> 'GeneratorLLVM':
        return match_.visit(node, self)

    def visit_Raise(self, node: ast.Raise) -> 'GeneratorLLVM':
        return label.visit_raise(node, self)

    def visit_Break(self, node: ast.Break) -> 'GeneratorLLVM':
        return while_.visit_break(node, self)

    def visit_Continue(self, node: ast.Continue) -> 'GeneratorLLVM':
        return while_.visit_continue(node, self)

    def visit_With(self, node: ast.With) -> 'GeneratorLLVM':
        return with_.visit(node, self)

    def visit_Pass(self, node: ast.Pass) -> 'GeneratorLLVM':
        return self

    def generic_visit(self, node: ast.AST) -> 'GeneratorLLVM':
        # 未实现的语句显式报错，避免静默丢代码（如 x += 1）
        if isinstance(node, ast.stmt):
            raise ValueError(f'unsupported statement: {type(node).__name__}')
        return super().generic_visit(node)
