import ast
import sys
from typing import TYPE_CHECKING
from llvmlite import ir

from parse import ctype, dbg, label

if TYPE_CHECKING:
    from generator import GeneratorLLVM

I32 = ir.IntType(32)


def _linkage(node: ast.FunctionDef) -> str:
    # @c.Static -> internal（不导出）；@c.Extern/无装饰器 -> external
    linkage = 'external'
    for d in node.decorator_list:
        ok = (isinstance(d, ast.Attribute)
              and isinstance(d.value, ast.Name) and d.value.id == 'c'
              and d.attr in ('Static', 'Extern'))
        if not ok:
            raise ValueError(
                f"{node.name}: unsupported decorator "
                f'{ast.dump(d)} (only @c.Static / @c.Extern)')
        if d.attr == 'Static':
            linkage = 'internal'
    return linkage


def _signature(node: ast.FunctionDef, gen=None):
    # 返回 (ret_ir, ret_void, ret_sign, ret_label,
    #       param_tys, param_infos[(name, ty, sign, label)])
    # gen：数组 size 宏（c.Define）求值用
    a: ast.arguments = node.args
    if (a.kwonlyargs or a.kwarg
            or a.defaults or a.kw_defaults):
        raise ValueError(
            f'{node.name}: only plain positional parameters supported')
    # a.vararg（*args）允许：标记 C 变参函数，形参本身不进签名
    params = a.posonlyargs + a.args
    for p in params:
        if p.annotation is None:
            raise ValueError(
                f"{node.name}: parameter '{p.arg}' needs a type annotation")

    if node.returns is None:
        ret_ir = ir.VoidType()
        ret_sign = False
        ret_void = True
        ret_label = None
    else:
        ann, quals = ctype.split_quals(node.returns)
        if quals - {'Const'}:
            raise ValueError(
                f"{node.name}: unsupported qualifier on return type")
        ret_ir, ret_sign = ctype.ir_type_sign(ann, gen)
        if isinstance(ret_ir, ir.ArrayType):
            raise ValueError(
                f"{node.name}: cannot return array type")
        ret_void = isinstance(ret_ir, ir.VoidType)
        ret_label = ctype.type_label(node.returns)

    param_tys: list[ir.Type] = []
    param_infos: list[tuple[str, ir.Type, bool, str | None]] = []
    for p in params:
        ann, quals = ctype.split_quals(p.annotation)
        if quals - {'Const'}:
            raise ValueError(
                f"{node.name}: unsupported qualifier on parameter "
                f"'{p.arg}'")
        ty, sign = ctype.ir_type_sign(ann, gen)
        if isinstance(ty, ir.VoidType):
            raise ValueError(
                f"{node.name}: parameter '{p.arg}' cannot be void")
        if isinstance(ty, ir.ArrayType):
            # C 规则：数组形参衰变为元素指针（int a[4] -> int *a）
            ty = ir.PointerType(ty.element)
        param_tys.append(ty)
        param_infos.append(
            (p.arg, ty, sign, ctype.type_label(p.annotation)))
    return (ret_ir, ret_void, ret_sign, ret_label,
            param_tys, param_infos)


def predeclare(node: ast.Module, gen: 'GeneratorLLVM') -> None:
    # 预扫描模块级 def：先按签名登记 ir.Function（无 body 的声明），
    # 使函数体之前的调用点也能拿到真实签名（arity 检查 + coerce）。
    # 签名非法的 def 跳过——visit 时会给出正式错误。
    seen: set[str] = set()
    for stmt in node.body:
        if not isinstance(stmt, ast.FunctionDef):
            continue
        if stmt.name in seen or stmt.name in gen.funcs \
                or stmt.name in gen.ext:
            raise ValueError(f'{stmt.name}: redefinition')
        seen.add(stmt.name)
        try:
            ret_ir, _, ret_sign, _, param_tys, param_infos = \
                _signature(stmt, gen)
        except Exception:
            continue
        gen.funcs[stmt.name] = ir.Function(
            gen.module,
            ir.FunctionType(ret_ir, param_tys,
                            var_arg=stmt.args.vararg is not None),
            stmt.name)
        gen.func_params[stmt.name] = [p[0] for p in param_infos]
        gen.func_sign[stmt.name] = ret_sign


def visit(node: ast.FunctionDef, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    if gen.in_func:
        raise ValueError(f'{node.name}: nested functions not supported')
    (ret_ir, ret_void, ret_sign, ret_label,
     param_tys, param_infos) = _signature(node, gen)

    gen.ret_void = ret_void
    gen.func_sign[node.name] = ret_sign
    gen.ret_ty = ret_ir if not ret_void else I32

    existing = gen.funcs.get(node.name)
    if existing is not None:
        if existing.blocks:
            raise ValueError(f'{node.name}: redefinition')
        fn = existing  # 预声明的函数：补 entry block 变定义
    else:
        fn = ir.Function(
            gen.module,
            ir.FunctionType(ret_ir, param_tys,
                            var_arg=node.args.vararg is not None),
            node.name)
        gen.funcs[node.name] = fn
        gen.func_params[node.name] = [p[0] for p in param_infos]
    linkage = _linkage(node)
    fn.linkage = linkage
    entry = fn.append_basic_block('entry')
    if gen.debug:
        sp = gen._dbg.subprogram(
            node, ret_ir, ret_sign, ret_label,
            [(t, s, l) for _, t, s, l in param_infos],
            internal=(linkage == 'internal'))
        fn.set_metadata('dbg', sp)
        gen.builder = dbg.wrap_builder(ir.IRBuilder(entry), gen)
    else:
        gen.builder = ir.IRBuilder(entry)
    # prologue（参数 alloca/store）归属 def 行：避免拿到上一函数
    # 末语句的陈旧行号或初始 0
    gen._dbg_line = node.lineno
    gen._dbg_col = node.col_offset + 1
    gen.in_func = True
    gen.cur_func = node.name
    # 函数体作用域 = DISubprogram 本身，不再套 DILexicalBlock
    gen.enter_scope(dbg_block=False)
    if gen.debug:
        # def 行锚点：asmfix.py 依赖 .s 里存在一条 def 行的
        # prologue_end .loc 来给函数序言补行号；无参函数没有
        # 参数初始化指令，def 行会没有任何行表项。volatile
        # 哑 store 不可被消除，保证机器码存在。仅 -g 时，
        # 代价 1 alloca + 1 movb。
        marker = gen.builder.alloca(ir.IntType(8), name='p2l_dbg_marker')
        gen.volatiles.add(marker.name)
        gen.builder.store(ir.Constant(ir.IntType(8), 0), marker)
    # 参数 -> entry alloca + store：与普通变量同构（可赋值、可 byref）。
    # entry 块此刻为空，alloca/store 自然成为首批指令。
    for argno, (arg, (pname, ty, sign, plabel)) in \
            enumerate(zip(fn.args, param_infos), 1):
        for outer in reversed(gen.vars[:-1]):
            if pname in outer:
                print(f"[P2L Warning] Line {node.lineno}: Parameter "
                      f"'{pname}' shadows an outer variable.",
                      file=sys.stderr)
                break
        alloca = gen.builder.alloca(ty, name=pname)
        gen.builder.store(gen.coerce(arg, ty), alloca)
        if gen.debug:
            gen._dbg.declare_var(alloca, pname, ty, sign, node.lineno,
                                 plabel, arg=argno)
        gen.vars[-1][pname] = alloca
        gen.signs[-1][pname] = sign
        gen.vtypes[-1][pname] = ty
        gen.mark(alloca, sign)
    # 标签预扫描：收集 c.Setlabel 并预建基本块，goto 可前向引用
    gen.labels = label.prescan(node.body, node.name, fn)
    for stmt in node.body:
        gen._stmt(stmt)
    gen.leave_scope()
    gen.in_func = False
    gen.cur_func = ''
    # ret 必须落在当前块（if/while 的汇合块可能不是 entry）；
    # entry 在分支后必然已终止，检查它会漏发 ret 产生非法 IR。
    if not gen.builder.block.is_terminated:
        # 隐式 return 0：指针返回 null（Constant(ptr,0) 会打印成
        # 非法的 `ret i8* 0`），与 return_.py 的裸 return 同规则
        default = ir.Constant(gen.ret_ty, None) \
            if isinstance(gen.ret_ty, ir.PointerType) \
            else ir.Constant(gen.ret_ty, 0)
        gen.builder.ret(None if gen.ret_void else default)
    # 未被访问的标签块（如 TYPE_CHECKING 死分支里的 Setlabel）
    # 补 unreachable，保证每个基本块都有终止符
    for blk in gen.labels.values():
        if not blk.is_terminated:
            ir.IRBuilder(blk).unreachable()
    gen.labels = {}
    if gen.debug:
        gen._dbg.leave_subprogram()
    return gen
