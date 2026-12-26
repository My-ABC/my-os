import ast
import os
import sys
from typing import TYPE_CHECKING
from llvmlite import ir

from parse import ctype, functiondef, litmark

if TYPE_CHECKING:
    from generator import GeneratorLLVM


# from M import a, b / from M import *
#
# M 解析为 src_dir 下的 .py 文件（a.b -> a/b.py）。找到则解析其顶层
# 定义，把公共名字绑定到当前作用域：
#   def f(...)      -> typed extern 声明（linker 与定义方 .o 解析）
#   x: t.CXxx      -> external global 声明
#   x: c.Define    -> 宏常量
#   import m        -> 模块名（m.f() 属性调用可用）
#   @c.Static 的 def -> 不导出，import 它报错
# 找不到 M.py 时按外部/内建模块处理：名字留待裸符号解析
# （调用走 ext_decl），不产生任何代码。

def visit(node: ast.ImportFrom, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    mod = node.module or ''
    base = gen.src_dir
    if node.level:
        # from . import x / from .c import x：相对当前文件目录
        base = os.path.abspath(os.path.join(
            gen.src_dir, *(['..'] * (node.level - 1))))
        if mod == '':
            # from . import a, b / from . import *：名字是子模块
            for a in node.names:
                if a.name == '*':
                    _star_modules(base, gen)
                    continue
                path = _find_module(a.name, gen, base)
                bound = a.asname or a.name
                if path is None:
                    raise ValueError(
                        f"cannot resolve relative import '{a.name}'")
                gen.imports.add(bound)
                _register_module(bound, path, gen,
                                 stub=_find_stub(a.name, gen, base))
            return gen
    path = _find_module(mod, gen, base)
    if path is None:
        if any(a.name == '*' for a in node.names):
            raise ValueError(f"from {mod} import *: module not found")
        return gen
    syms = _collect(path, gen, [], _find_stub(mod, gen, base))
    for a in node.names:
        if a.name == '*':
            for name, (kind, obj) in syms.items():
                if name.startswith('_'):
                    continue
                _bind(name, name, kind, obj, gen, mod)
        else:
            if a.name not in syms:
                # 子模块回退：from a import b -> a/b.py 或 a/b/__init__.py
                # （Python：__init__ 属性优先，找不到才试子模块）
                sub = _find_module(f'{mod}.{a.name}', gen, base)
                if sub is not None:
                    local = a.asname or a.name
                    gen.imports.add(local)
                    _register_module(
                        local, sub, gen,
                        stub=_find_stub(f'{mod}.{a.name}', gen, base))
                    continue
                raise ValueError(
                    f"module '{mod}' has no exported name '{a.name}'")
            kind, obj = syms[a.name]
            _bind(a.name, a.asname or a.name, kind, obj, gen, mod)
    return gen


def _find_module(mod: str, gen: 'GeneratorLLVM',
                 base: str | None = None) -> str | None:
    # 解析顺序：base（模块自身目录/相对导入基准）-> src_dir（本文件目录）
    # -> root_dir（项目根，build.py 设置；独立编译时 = src_dir）。
    # 支持包布局下 a/lib.py 里 `import c` 找 a/c.py、`import a.c` 找根下 a/c.py。
    rel = mod.replace('.', '/')
    # 普通根（base/src_dir/root_dir）匹配 .py + .pyi；stub_dirs
    # （--include，对标 C 的 include/）只匹配 .pyi——实现永远优先，
    # 存根目录垫底，保证任何 .py 都能压过 .pyi。
    roots = [(d, False) for d in (base, gen.src_dir, gen.root_dir) if d]
    roots += [(d, True) for d in gen.stub_dirs]
    for d, stub_only in dict.fromkeys(roots):   # 去重保序
        # .py 优先于 .pyi（实现文件的导出最全）；.pyi 是存根/头文件
        # 等价物，只提供声明、不产生 IR，因此不进 gen.deps
        # （build.py 只编译 deps 里的 .py）。
        # 包优先：a/b/__init__.py(i) 先于 a/b.py(i)（同 CPython）
        cands = (os.path.join(d, rel, '__init__.pyi'),
                 os.path.join(d, rel + '.pyi')) if stub_only else (
                 os.path.join(d, rel, '__init__.py'),
                 os.path.join(d, rel + '.py'),
                 os.path.join(d, rel, '__init__.pyi'),
                 os.path.join(d, rel + '.pyi'))
        for cand in cands:
            if os.path.isfile(cand):
                if cand.endswith('.py'):
                    gen.deps.add(os.path.realpath(cand))
                return cand
    return None


def _find_stub(mod: str, gen: 'GeneratorLLVM',
               base: str | None = None) -> str | None:
    # _find_module 的 .pyi 专用版：同一搜索顺序但只匹配存根。
    # 用于给已解析的 .py 模块找接口契约（.pyi 声明即导出集，
    # .py 有而 .pyi 没有的名字视同 @c.Static 不导出）。
    rel = mod.replace('.', '/')
    roots = [(d, False) for d in (base, gen.src_dir, gen.root_dir) if d]
    roots += [(d, True) for d in gen.stub_dirs]
    for d, _ in dict.fromkeys(roots):
        for cand in (os.path.join(d, rel, '__init__.pyi'),
                     os.path.join(d, rel + '.pyi')):
            if os.path.isfile(cand):
                return cand
    return None


def merge_self_stub(gen: 'GeneratorLLVM') -> None:
    # 同名 .pyi 的 c.Define 宏并入当前模块命名空间（.pyi+.py 合并）：
    # 存根先载、.py 自身的 c.Define 后写覆盖——实现为准。
    # 函数/全局不合并：.py 是自身定义的唯一权威，避免 extern 冲突。
    # 查找顺序：同目录同名 .pyi -> root_dir 相对模块路径经
    # _find_stub（覆盖 src_dir/root_dir/stub_dirs 各根下的
    # 同路径 .pyi）。不设裸文件名兜底——避免无关同名 .pyi 误匹配。
    cur = gen.cur_file
    if not cur or not cur.endswith('.py'):
        return
    cands = [os.path.splitext(cur)[0] + '.pyi']
    if gen.root_dir:
        rel = os.path.relpath(cur, gen.root_dir)
        if not rel.startswith('..'):
            mod = os.path.splitext(rel)[0].replace(os.sep, '.')
            p = _find_stub(mod, gen)
            if p is not None:
                cands.append(p)
    seen: set[str] = set()
    for path in cands:
        real = os.path.realpath(path)
        if real in seen or not os.path.isfile(real):
            continue
        seen.add(real)
        with open(real) as f:
            src = f.read()
        tree = ast.parse(src, filename=real)
        litmark.mark(tree, src)
        for stmt in tree.body:
            if isinstance(stmt, ast.AnnAssign) \
                    and isinstance(stmt.target, ast.Name) \
                    and _is_define(stmt):
                v = ctype.int_literal(stmt.value)
                if v is None:
                    raise ValueError(
                        f'{real}: c.Define requires int constant')
                gen.macros[stmt.target.id] = v
        return   # 只用解析顺序里第一个命中的存根


def _is_define(stmt: ast.AnnAssign) -> bool:
    ann = stmt.annotation
    return (isinstance(ann, ast.Attribute) and ann.attr == 'Define'
            and isinstance(ann.value, ast.Name) and ann.value.id == 'c')


def _is_static(stmt: ast.FunctionDef) -> bool:
    for d in stmt.decorator_list:
        if (isinstance(d, ast.Attribute) and d.attr == 'Static'
                and isinstance(d.value, ast.Name) and d.value.id == 'c'):
            return True
    return False


def _is_overload(stmt: ast.FunctionDef) -> bool:
    # .pyi 里的 @overload 只是类型层面的多签名声明，不导出
    for d in stmt.decorator_list:
        if (isinstance(d, ast.Name) and d.id == 'overload') or \
                (isinstance(d, ast.Attribute) and d.attr == 'overload'):
            return True
    return False


def _disp(path: str, gen: 'GeneratorLLVM') -> str:
    # 循环链显示：优先相对项目根/源目录的路径，太长退回 basename
    for base in (gen.root_dir, gen.src_dir):
        if base:
            r = os.path.relpath(path, base)
            if not r.startswith('..'):
                return r
    return os.path.basename(path)


def _collect(path: str, gen: 'GeneratorLLVM',
             stack: list[str],
             stub: str | None = None) -> dict[str, tuple[str, object]]:
    # 收集模块顶层公共名字 -> (kind, payload)；递归处理其自身
    # 的 from-import（再导出）。stack 是祖先链：命中即循环导入
    # （菱形导入不在链上，允许重复收集——各自独立解析）。
    # stub 是配对的 .pyi 接口契约：存在时以其顶层名字整体替换
    # 导出集——.py 声明的名字不在 .pyi 里即视同 @c.Static。
    real = os.path.realpath(path)
    if real in stack:
        chain = ' -> '.join(_disp(p, gen) for p in stack + [real])
        raise ValueError(f'circular import: {chain}')
    stack = stack + [real]
    base = os.path.dirname(real)   # 本模块自身目录（相对导入基准）
    with open(path) as f:
        src = f.read()
    tree = ast.parse(src, filename=path)
    litmark.mark(tree, src)
    out = _scan(tree, base, gen, stack)
    if stub is not None \
            and os.path.realpath(stub) != real:
        sreal = os.path.realpath(stub)
        with open(stub) as f:
            ssrc = f.read()
        stree = ast.parse(ssrc, filename=stub)
        litmark.mark(stree, ssrc)
        out = _scan(stree, os.path.dirname(sreal), gen, stack)
    return out


def _scan(tree: ast.Module, base: str,
          gen: 'GeneratorLLVM',
          stack: list[str]) -> dict[str, tuple[str, object]]:
    out: dict[str, tuple[str, object]] = {}
    for stmt in tree.body:
        if isinstance(stmt, ast.FunctionDef):
            if not _is_static(stmt) and not _is_overload(stmt):
                out[stmt.name] = ('func', stmt)
        elif isinstance(stmt, ast.AnnAssign) \
                and isinstance(stmt.target, ast.Name):
            _, q = ctype.split_quals(stmt.annotation)
            if 'Static' in q:
                continue   # internal linkage：与 @c.Static 函数同规则不导出
            kind = 'define' if _is_define(stmt) else 'global'
            out[stmt.target.id] = (kind, stmt)
        elif isinstance(stmt, ast.Import):
            for a in stmt.names:
                bound = a.asname or a.name.split('.')[0]
                # 绑定的是顶层包：import a.b 记录 'a'（a/__init__.py）的
                # 路径；asname 时记录完整点分路径。解析不到退回模块名
                # 由绑定方再解析
                target = a.name if a.asname else a.name.split('.')[0]
                p = _find_module(target, gen, base)
                if p is not None:
                    out[bound] = ('module',
                                  (p, _find_stub(target, gen, base)))
                else:
                    out[bound] = ('module', (target, None))
        elif isinstance(stmt, ast.ImportFrom):
            # 嵌套 from-import：相对被收集文件自身目录解析，
            # level>0 同样支持（from .c import x / from . import c）
            nbase = base
            if stmt.level:
                nbase = os.path.abspath(os.path.join(
                    base, *(['..'] * (stmt.level - 1))))
            if not stmt.module:
                # from . import c：名字是子模块
                for a in stmt.names:
                    if a.name == '*':
                        continue
                    p = _find_module(a.name, gen, nbase)
                    if p is not None:
                        out[a.asname or a.name] = (
                            'module',
                            (p, _find_stub(a.name, gen, nbase)))
                continue
            sub = _find_module(stmt.module, gen, nbase)
            if sub is not None:
                subsyms = _collect(
                    sub, gen, stack,
                    _find_stub(stmt.module, gen, nbase))
                for a in stmt.names:
                    if a.name == '*':
                        for n, so in subsyms.items():
                            if not n.startswith('_'):
                                out.setdefault(n, so)
                    elif a.name in subsyms:
                        out[a.asname or a.name] = subsyms[a.name]
                    else:
                        # 子模块回退（from a import b -> a/b.py）
                        p = _find_module(f'{stmt.module}.{a.name}',
                                         gen, nbase)
                        if p is not None:
                            out[a.asname or a.name] = (
                                'module',
                                (p, _find_stub(
                                    f'{stmt.module}.{a.name}',
                                    gen, nbase)))
    return out


def _warn(msg: str) -> None:
    print(f'[P2L Warning] {msg}', file=sys.stderr)


def _bind(name: str, local: str, kind: str, obj: object,
          gen: 'GeneratorLLVM', mod: str) -> None:
    # 重绑定警告：同一裸名被不同来源再次导入时提示。
    # 函数/全局/宏按 (来源模块, 原名) 判同；模块按解析后路径判同
    # （m1/m2 都 `import t` 再导出同一个 t -> 静默）。
    if kind == 'module':
        mpath = obj[0] if isinstance(obj, tuple) else obj
        key = os.path.realpath(mpath) \
            if isinstance(mpath, str) and os.path.isfile(mpath) else mpath
        ident = ('module', key if isinstance(key, str) else str(key))
    else:
        ident = ('sym', f'{mod}:{name}')
    prev = gen.imported_names.get(local)
    if prev is not None and prev != ident:
        _warn(f"'{local}' rebound by import from '{mod}' "
              f"(previously: {prev[1]})")
    gen.imported_names[local] = ident
    if kind == 'func':
        _bind_func(name, local, obj, gen, mod)
    elif kind == 'global':
        _bind_global(name, local, obj, gen, mod)
    elif kind == 'define':
        _bind_define(name, local, obj, gen, mod)
    else:  # module（obj 为 (路径|模块名, stub) 二元组）
        gen.imports.add(local)
        # 再导出的本地模块：同步注册限定名（m.f() 可用 typed 调用）
        mpath, mstub = obj if isinstance(obj, tuple) \
            else (obj, None)
        sub = mpath if isinstance(mpath, str) \
            and os.path.isfile(mpath) \
            else _find_module(str(mpath), gen)
        if sub is not None:
            if mstub is None and isinstance(mpath, str) \
                    and not os.path.isfile(mpath):
                mstub = _find_stub(mpath, gen)
            _register_module(local, sub, gen, stub=mstub)


def _star_modules(base: str, gen: 'GeneratorLLVM') -> None:
    # from . import *：当前目录所有 .py 兄弟模块注册为限定导出
    # （helpers.f() 形式；不绑裸名）。跳过自身与 _ 开头文件。
    # 同名 .pyi 存根已由 _collect 的 stub 配对覆盖，不重复注册。
    cur = os.path.abspath(gen.cur_file) if gen.cur_file else ''
    names = set()
    for fn in sorted(os.listdir(base)):
        if fn.endswith('.py'):
            names.add(fn[:-3])
    for fn in sorted(os.listdir(base)):
        if fn.endswith('.pyi'):
            stem = fn[:-4]
            if stem + '.py' in names:
                continue   # 有 .py 实现：存根经 stub 配对生效
        elif fn.endswith('.py'):
            stem = fn[:-3]
        else:
            continue
        if stem.startswith('_'):
            continue
        path = os.path.join(base, fn)
        if cur and os.path.abspath(path) == cur:
            continue
        bound = stem
        gen.imports.add(bound)
        if fn.endswith('.py'):
            gen.deps.add(os.path.realpath(path))
        _register_module(bound, path, gen,
                         stub=None if fn.endswith('.pyi')
                         else _find_stub(stem, gen, base))


def _register_module(bound: str, path: str,
                     gen: 'GeneratorLLVM',
                     _seen: set[str] | None = None,
                     stub: str | None = None) -> None:
    # import m [as x] / 包前缀：把模块的公共名字注册为 'x.name' 限定符，
    # 不绑定裸名（Python 语义：只能通过模块对象访问）。
    # 'module' 类名字（__init__ 里的 from . import sub / import sub）
    # 递归注册为 'x.sub.name'——对应 Python 的包属性链 a.b.f()。
    # _seen 防模块循环再导出导致的无限递归。
    gen.qual_mods.add(bound)
    seen = set(_seen) if _seen is not None else set()
    real = os.path.realpath(path)
    if real in seen:
        return
    seen.add(real)
    for name, (kind, obj) in _collect(path, gen, [], stub).items():
        if name.startswith('_'):
            continue
        q = f'{bound}.{name}'
        if kind == 'func':
            _bind_qual_func(q, name, obj, gen)
        elif kind == 'global':
            _bind_qual_global(q, name, obj, gen)
        elif kind == 'define':
            v = obj.value
            if isinstance(v, ast.Constant) and isinstance(v.value, int):
                gen.qual_macros[q] = v.value
        else:  # module：子模块/再导出模块，递归注册限定名前缀
            spath, sstub = obj if isinstance(obj, tuple) \
                else (obj, None)
            sub = spath if isinstance(spath, str) \
                and os.path.isfile(spath) \
                else _find_module(str(spath), gen)
            if sub is not None:
                _register_module(q, sub, gen, seen, stub=sstub)


def _bind_qual_func(q: str, name: str, node: ast.FunctionDef,
                    gen: 'GeneratorLLVM') -> None:
    # q = 'm.f'（限定名），name = LLVM 符号名
    try:
        ret_ir, _, _, ret_sign, param_tys, param_infos = \
            functiondef._signature(node, gen)
    except Exception:
        return   # 签名非法的函数由定义方编译时报错
    fty = ir.FunctionType(ret_ir, param_tys,
                          var_arg=node.args.vararg is not None)
    existing = gen.sym_funcs.get(name)
    if existing is not None:
        if str(existing.function_type) != str(fty):
            raise ValueError(
                f"conflicting import of '{name}': "
                f'{existing.function_type} vs {fty}')
        fn = existing
    else:
        if name in gen.funcs or name in gen.ext:
            _warn(f"qualified '{q}' skipped: symbol '{name}' "
                  f'conflicts with a local definition')
            return
        fn = ir.Function(gen.module, fty, name)
        gen.sym_funcs[name] = fn
    gen.qual_funcs[q] = fn
    gen.func_params[q] = [p[0] for p in param_infos]
    gen.func_sign[q] = ret_sign


def _bind_qual_global(q: str, name: str, node: ast.AnnAssign,
                      gen: 'GeneratorLLVM') -> None:
    ann, quals = ctype.split_quals(node.annotation)
    ty, sign = ctype.ir_type_sign(ann, gen)
    if isinstance(ty, ir.VoidType):
        return
    existing = gen.module.globals.get(name)
    if existing is not None and existing.initializer is not None:
        _warn(f"qualified '{q}' skipped: global '{name}' "
              f'conflicts with a local definition')
        return
    g = existing if existing is not None else \
        ir.GlobalVariable(gen.module, ty, name)
    if existing is None:
        g.linkage = 'external'
    if 'Volatile' in quals:
        gen.volatiles.add(g.name)
    if 'Const' in quals:
        g.global_constant = True
    gen.qual_globals[q] = g
    gen.qual_signs[q] = sign


def _bind_func(name: str, local: str, node: ast.FunctionDef,
               gen: 'GeneratorLLVM', mod: str) -> None:
    # LLVM 符号名恒为原名 name；local 是本地绑定名（支持 as 别名）
    if local in gen.funcs:
        _warn(f"imported '{name}' from '{mod}' shadowed by local "
              f"definition of '{local}'")
        return
    try:
        ret_ir, _, _, ret_sign, param_tys, param_infos = \
            functiondef._signature(node, gen)
    except Exception as e:
        raise ValueError(
            f"cannot import '{name}' from '{mod}': {e}") from e
    fty = ir.FunctionType(ret_ir, param_tys,
                          var_arg=node.args.vararg is not None)
    existing = gen.sym_funcs.get(name)
    if existing is not None:
        if str(existing.function_type) != str(fty):
            raise ValueError(
                f"conflicting import of '{name}': "
                f'{existing.function_type} vs {fty}')
        gen.imported_funcs[local] = existing   # 别名复用同一 declare
    else:
        if name in gen.funcs or name in gen.ext:
            raise ValueError(
                f"imported symbol '{name}' conflicts with a local "
                f"definition/declaration")
        fn = ir.Function(gen.module, fty, name)  # declare only
        gen.sym_funcs[name] = fn
        gen.imported_funcs[local] = fn
    gen.func_params[local] = [p[0] for p in param_infos]
    gen.func_sign[local] = ret_sign


def _bind_global(name: str, local: str, node: ast.AnnAssign,
                 gen: 'GeneratorLLVM', mod: str) -> None:
    ann, quals = ctype.split_quals(node.annotation)
    ty, sign = ctype.ir_type_sign(ann, gen)
    if isinstance(ty, ir.VoidType):
        raise ValueError(
            f"cannot import '{name}' from '{mod}': void type")
    scope = gen.vars[-1]
    if local in scope:
        old = scope[local]
        # 同一 extern 的重复导入（named + star）-> 静默跳过
        if isinstance(old, ir.GlobalVariable) and old.initializer is None:
            return
        _warn(f"imported global '{name}' from '{mod}' shadowed by "
              f"local '{local}'")
        return
    # LLVM 符号名恒为原名 name
    existing = gen.module.globals.get(name)
    if existing is not None:
        if existing.initializer is not None:
            raise ValueError(
                f"imported global '{name}' conflicts with a local "
                f"definition")
        g = existing                      # 复用已有 extern 声明
    else:
        g = ir.GlobalVariable(gen.module, ty, name)
        g.linkage = 'external'
    if 'Volatile' in quals:
        gen.volatiles.add(g.name)
    if 'Const' in quals:
        g.global_constant = True
        gen.consts[-1].add(local)
    scope[local] = g
    gen.signs[-1][local] = sign
    gen.vtypes[-1][local] = ty
    gen.mark(g, sign)


def _bind_define(name: str, local: str, node: ast.AnnAssign,
                 gen: 'GeneratorLLVM', mod: str) -> None:
    v = ctype.int_literal(node.value)
    if v is None:
        raise ValueError(
            f"cannot import '{name}' from '{mod}': "
            f'c.Define requires int constant')
    if local in gen.macros and gen.macros[local] != v:
        _warn(f"macro '{local}' redefined by import from '{mod}'")
    gen.macros[local] = v
