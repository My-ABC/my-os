import ast
from llvmlite import ir

from llvm.types import SCALARS, ir_type

I32 = ir.IntType(32)
I8 = ir.IntType(8)


class LlvmGen(ast.NodeVisitor):
    """AST -> LLVM IR（llvmlite）。与 C 后端并存，语义尽量对齐。"""

    def __init__(self):
        self.module = ir.Module()
        self.module.triple = 'i386-unknown-unknown'
        self.imports: set[str] = set()
        self.macros: dict[str, int] = {}          # c.Define 整型常量
        self.funcs: dict[str, ir.Function] = {}   # 本文件定义的函数
        self.ext: dict[str, ir.Function] = {}     # 外部声明（vararg）
        self.vars: list[dict[str, ir.Value]] = [{}]  # 作用域栈，值为 alloca/global 指针
        self.builder: ir.IRBuilder | None = None
        self.in_func = False
        self.ret_ty = I32
        self.ret_void = False
        self._str_id = 0

    def get(self) -> str:
        return str(self.module)

    # ---------- 语句 ----------

    def visit_Module(self, node: ast.Module) -> 'LlvmGen':
        for stmt in node.body:
            self.visit(stmt)
        return self

    def visit_Import(self, node: ast.Import) -> 'LlvmGen':
        for a in node.names:
            self.imports.add(a.asname or a.name)
        return self

    def visit_FunctionDef(self, node: ast.FunctionDef) -> 'LlvmGen':
        a: ast.arguments = node.args
        if (a.posonlyargs or a.args or a.kwonlyargs
                or a.vararg or a.kwarg or a.defaults or a.kw_defaults):
            raise ValueError(f'{node.name}: parameters not supported yet')

        if node.returns is None:
            ret_ir = ir.VoidType()
            self.ret_void = True
        else:
            ret_ir = ir_type(node.returns)
            self.ret_void = False
        self.ret_ty = ret_ir if not self.ret_void else I32

        fn = ir.Function(self.module, ir.FunctionType(ret_ir, []), node.name)
        self.funcs[node.name] = fn
        entry = fn.append_basic_block('entry')
        self.builder = ir.IRBuilder(entry)
        self.in_func = True
        self.vars.append({})
        for stmt in node.body:
            self._stmt(stmt)
        self.vars.pop()
        self.in_func = False
        if not entry.is_terminated:
            self.builder.ret(None if self.ret_void else ir.Constant(self.ret_ty, 0))
        return self

    def _stmt(self, node: ast.stmt) -> None:
        # LLVM 不需要空行/缩进，直接分发；Ellipsis 占位跳过
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) \
                and node.value.value is Ellipsis:
            return
        self.visit(node)

    def visit_Return(self, node: ast.Return) -> 'LlvmGen':
        assert self.builder is not None
        if node.value is None:
            self.builder.ret(None if self.ret_void else ir.Constant(self.ret_ty, 0))
        else:
            if self.ret_void:
                raise ValueError('void function cannot return a value')
            v = self.coerce(self.emit(node.value), self.ret_ty)
            self.builder.ret(v)
        return self

    def visit_Expr(self, node: ast.Expr) -> 'LlvmGen':
        v = node.value
        if isinstance(v, ast.Call):
            self.emit_call(v)  # 仅为副作用，丢弃返回值
            return self
        raise ValueError(f'expression statements must be calls: {ast.dump(v)}')

    def visit_AnnAssign(self, node: ast.AnnAssign) -> 'LlvmGen':
        ann = node.annotation
        # c.Define -> 宏常量表
        if isinstance(ann, ast.Attribute) and ann.attr == 'Define':
            if not isinstance(node.target, ast.Name):
                raise ValueError('define target must be a name')
            if not (isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, int)):
                raise ValueError('llvm backend: c.Define only supports int constants')
            self.macros[node.target.id] = node.value.value
            return self

        ty = ir_type(ann)
        if not isinstance(node.target, ast.Name):
            raise ValueError('declare target must be a name')
        name = node.target.id
        scope = self.vars[-1]

        if name in scope:
            # 重复注解 -> 赋值
            if node.value is not None:
                self._store_name(name, self.emit(node.value))
            return self

        if not self.in_func:
            # 模块级 -> LLVM global（初始化必须是常量）
            init = ir.Constant(ty, 0)
            if node.value is not None:
                v = self.emit(node.value)
                if not isinstance(v, ir.Constant):
                    raise ValueError('module-level init must be constant')
                init = self.coerce(v, ty)
            g = ir.GlobalVariable(self.module, ty, name)
            g.initializer = init
            scope[name] = g
            return self

        alloca = self.builder.alloca(ty, name=name)
        scope[name] = alloca
        if node.value is not None:
            self._store_name(name, self.emit(node.value))
        return self

    def visit_Assign(self, node: ast.Assign) -> 'LlvmGen':
        if len(node.targets) != 1:
            raise ValueError('multiple assign targets not supported yet')
        target = node.targets[0]
        val = self.emit(node.value)
        if isinstance(target, ast.Name):
            self._store_name(target.id, val)
        elif isinstance(target, ast.Subscript):
            ptr = self._lvalue_ptr(target)
            elem_ty = ptr.type.pointee
            self.builder.store(self.coerce(val, elem_ty), ptr)
        else:
            raise ValueError(f'unsupported assign target: {ast.dump(target)}')
        return self

    def visit_With(self, node: ast.With) -> 'LlvmGen':
        # with c.scope(): ... -> IR 无块概念，直接透明访问函数体
        if len(node.items) != 1:
            raise ValueError('with: only single item supported')
        item = node.items[0]
        ctx = item.context_expr
        if item.optional_vars is not None or not (
                isinstance(ctx, ast.Call)
                and isinstance(ctx.func, ast.Attribute)
                and ctx.func.attr == 'scope'
                and isinstance(ctx.func.value, ast.Name)
                and ctx.func.value.id == 'c'
                and not ctx.args and not ctx.keywords):
            raise ValueError(f'unsupported with expr: {ast.dump(ctx)}')
        for stmt in node.body:
            self._stmt(stmt)
        return self

    # ---------- 变量存取 ----------

    def _lookup(self, name: str) -> ir.Value:
        for scope in reversed(self.vars):
            if name in scope:
                return scope[name]
        raise ValueError(f'undeclared variable: {name}')

    def _store_name(self, name: str, val: ir.Value) -> None:
        assert self.builder is not None
        ptr = self._lookup(name)
        elem_ty = ptr.type.pointee
        self.builder.store(self.coerce(val, elem_ty), ptr)

    def _lvalue_ptr(self, node: ast.expr) -> ir.Value:
        # lvalue -> 指向元素的指针
        assert self.builder is not None
        if isinstance(node, ast.Name):
            return self._lookup(node.id)
        if isinstance(node, ast.Subscript):
            base = self.emit(node.value)
            if not isinstance(base.type, ir.PointerType):
                raise ValueError('subscript of non-pointer')
            idx = self.coerce(self.emit(node.slice), I32)
            return self.builder.gep(base, [idx])
        raise ValueError(f'unsupported lvalue: {ast.dump(node)}')

    # ---------- 表达式 ----------

    def emit(self, node: ast.expr) -> ir.Value:
        if isinstance(node, ast.Constant):
            return self._const(node.value)
        if isinstance(node, ast.Name):
            if node.id in self.macros:
                return ir.Constant(I32, self.macros[node.id])
            assert self.builder is not None
            return self.builder.load(self._lookup(node.id))
        if isinstance(node, ast.UnaryOp):
            return self._unary(node)
        if isinstance(node, ast.BinOp):
            return self._binop(node)
        if isinstance(node, ast.Compare):
            return self._compare(node)
        if isinstance(node, ast.Call):
            return self.emit_call(node)
        if isinstance(node, ast.Subscript):
            ptr = self._lvalue_ptr(node)
            assert self.builder is not None
            return self.builder.load(ptr)
        raise ValueError(f'unsupported expr: {ast.dump(node)}')

    def _const(self, v) -> ir.Value:
        if v is True:
            return ir.Constant(I32, 1)
        if v is False or v is None:
            return ir.Constant(I32, 0)
        if isinstance(v, int):
            return ir.Constant(I32, v)
        if isinstance(v, float):
            return ir.Constant(ir.DoubleType(), v)
        if isinstance(v, str):
            return self._string_ptr(v)
        raise ValueError(f'unsupported constant: {ast.dump(v)!r}')

    def _string_ptr(self, s: str) -> ir.Value:
        assert self.builder is not None
        self._str_id += 1
        n = len(s.encode()) + 1
        arr = ir.ArrayType(I8, n)
        g = ir.GlobalVariable(self.module, arr, f'.str{self._str_id}')
        g.linkage = 'private'
        g.unnamed_addr = True
        g.initializer = ir.Constant(
            arr, [ir.Constant(I8, b) for b in s.encode()] + [ir.Constant(I8, 0)])
        z = ir.Constant(I32, 0)
        return self.builder.gep(g, [z, z])

    def _unary(self, node: ast.UnaryOp) -> ir.Value:
        assert self.builder is not None
        v = self.emit(node.operand)
        if isinstance(node.op, ast.UAdd):
            return v
        if isinstance(node.op, ast.USub):
            return self._neg(v)
        if isinstance(node.op, ast.Not):
            if isinstance(v.type, ir.IntType):
                return self.builder.icmp_signed('==', v, ir.Constant(v.type, 0))
            return self.builder.fcmp_ordered('oeq', v, ir.Constant(v.type, 0.0))
        raise ValueError(f'unsupported unary op: {ast.dump(node.op)}')

    def _neg(self, v: ir.Value) -> ir.Value:
        assert self.builder is not None
        if isinstance(v.type, ir.IntType):
            return self.builder.sub(ir.Constant(v.type, 0), v)
        return self.builder.fsub(ir.Constant(v.type, 0.0), v)

    BINOPS = {'Add': 'add', 'Sub': 'sub', 'Mult': 'mul',
              'Div': 'sdiv', 'Mod': 'srem',
              'LShift': 'shl', 'RShift': 'ashr',
              'BitAnd': 'and_', 'BitOr': 'or_', 'BitXor': 'xor'}
    FCMP = {'Lt': 'olt', 'LtE': 'ole', 'Gt': 'ogt', 'GtE': 'oge',
            'Eq': 'oeq', 'NotEq': 'une'}
    ICMP = {'Lt': 'slt', 'LtE': 'sle', 'Gt': 'sgt', 'GtE': 'sge',
            'Eq': 'eq', 'NotEq': 'ne'}

    def _binop(self, node: ast.BinOp) -> ir.Value:
        assert self.builder is not None
        name = type(node.op).__name__
        if name not in self.BINOPS:
            raise ValueError(f'unsupported binop: {name}')
        l = self.emit(node.left)
        r = self.emit(node.right)
        ty = self._common_ty(l.type, r.type)
        l = self.coerce(l, ty)
        r = self.coerce(r, ty)
        if isinstance(ty, ir.IntType):
            return getattr(self.builder, self.BINOPS[name])(l, r)
        # 浮点
        m = {'Add': 'fadd', 'Sub': 'fsub', 'Mult': 'fmul',
             'Div': 'fdiv', 'Mod': 'frem'}.get(name)
        if m is None:
            raise ValueError(f'unsupported float binop: {name}')
        return getattr(self.builder, m)(l, r)

    def _common_ty(self, lt: ir.Type, rt: ir.Type) -> ir.Type:
        if lt == rt:
            return lt
        if isinstance(lt, ir.IntType) and isinstance(rt, ir.IntType):
            return lt if lt.width >= rt.width else rt
        if isinstance(lt, ir.DoubleType) or isinstance(rt, ir.DoubleType):
            return ir.DoubleType()
        if isinstance(lt, ir.FloatType) or isinstance(rt, ir.FloatType):
            return ir.FloatType()
        raise ValueError(f'incompatible operand types: {lt} vs {rt}')

    def _compare(self, node: ast.Compare) -> ir.Value:
        # 链式比较 a < b < c -> (a<b) & (b<c)，结果 i1
        assert self.builder is not None
        result = None
        left = node.left
        for op, comp in zip(node.ops, node.comparators):
            name = type(op).__name__
            if name in ('Is', 'IsNot'):
                name = 'Eq' if name == 'Is' else 'NotEq'
            l = self.emit(left)
            r = self.emit(comp)
            ty = self._common_ty(l.type, r.type)
            l = self.coerce(l, ty)
            r = self.coerce(r, ty)
            if isinstance(ty, ir.IntType):
                c = self.builder.icmp_signed(self.ICMP[name], l, r)
            else:
                c = self.builder.fcmp_ordered(self.FCMP[name], l, r)
            result = c if result is None else self.builder.and_(result, c)
            left = comp
        return result

    def _c_attr(self, func: ast.expr) -> str | None:
        if (isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id == 'c'):
            return func.attr
        return None

    def emit_call(self, node: ast.Call) -> ir.Value:
        assert self.builder is not None
        if node.keywords:
            raise ValueError('keyword arguments not supported yet')
        cattr = self._c_attr(node.func)
        if cattr == 'byref':
            if len(node.args) != 1:
                raise ValueError('c.byref takes exactly one argument')
            return self._lvalue_ptr(node.args[0])
        if cattr == 'getadr':
            if len(node.args) != 1:
                raise ValueError('c.getadr takes exactly one argument')
            return self._lvalue_ptr(node.args[0])
        if cattr == 'getval':
            if len(node.args) != 1:
                raise ValueError('c.getval takes exactly one argument')
            p = self.emit(node.args[0])
            if not isinstance(p.type, ir.PointerType):
                raise ValueError('c.getval of non-pointer')
            return self.builder.load(p)
        if cattr == 'byref':
            # 到达这里说明不在调用参数位置
            raise ValueError('c.byref only allowed as a function argument')

        # 普通调用
        func = node.func
        if isinstance(func, ast.Name):
            fname = func.id
        elif (isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id in self.imports):
            fname = func.attr
        else:
            raise ValueError(f'unsupported call target: {ast.dump(func)}')

        args = [self._arg_value(a) for a in node.args]
        if fname in self.funcs:
            fn = self.funcs[fname]
        else:
            fn = self.ext_decl(fname)
        return self.builder.call(fn, args, '')

    def _arg_value(self, node: ast.expr) -> ir.Value:
        # 调用参数：c.byref -> 指针，其它正常求值
        if (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == 'byref'
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == 'c'):
            if node.keywords or len(node.args) != 1:
                raise ValueError('c.byref takes exactly one argument')
            return self._lvalue_ptr(node.args[0])
        return self.emit(node)

    def ext_decl(self, name: str) -> ir.Function:
        # 外部函数统一按 i32 (...) 声明（i386 cdecl 全栈传参，签名宽松）
        if name not in self.ext:
            fty = ir.FunctionType(I32, [], var_arg=True)
            self.ext[name] = ir.Function(self.module, fty, name)
        return self.ext[name]

    # ---------- 类型转换 ----------

    def coerce(self, v: ir.Value, ty: ir.Type) -> ir.Value:
        if v.type == ty:
            return v
        if isinstance(v, ir.Constant) and isinstance(v.type, ir.IntType) \
                and isinstance(ty, ir.IntType):
            return ir.Constant(ty, v.constant)
        assert self.builder is not None
        if isinstance(v.type, ir.IntType) and isinstance(ty, ir.IntType):
            if v.type.width < ty.width:
                return self.builder.sext(v, ty)
            return self.builder.trunc(v, ty)
        if isinstance(v.type, ir.IntType) and isinstance(ty, (ir.FloatType, ir.DoubleType)):
            return self.builder.sitofp(v, ty)
        if isinstance(v.type, (ir.FloatType, ir.DoubleType)) and isinstance(ty, ir.IntType):
            return self.builder.fptosi(v, ty)
        raise ValueError(f'cannot coerce {v.type} to {ty}')
