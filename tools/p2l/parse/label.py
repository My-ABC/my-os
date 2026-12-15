import ast
from typing import TYPE_CHECKING
from llvmlite import ir

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def setlabel_call(node: ast.expr) -> ast.Call | None:
    # c.Setlabel("name") 形式的调用节点；否则 None
    if (isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == 'Setlabel'
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == 'c'):
        return node
    return None


def label_name(call: ast.Call, what: str = 'c.Setlabel') -> str:
    # 校验 c.Setlabel("lit") / c.Goto("lit") 形态，返回标签名字面量
    if call.keywords or len(call.args) != 1 \
            or not isinstance(call.args[0], ast.Constant) \
            or not isinstance(call.args[0].value, str):
        raise ValueError(f'{what} requires a single string literal')
    name = call.args[0].value
    if not name:
        raise ValueError(f'{what}: empty label name')
    return name


def is_label_stmt(node: ast.stmt) -> bool:
    # 标签定义语句：c.Setlabel("x") 或 with c.Setlabel("x"): ...
    # 死代码跳过逻辑需豁免——goto 的目标块必须落在真实块上
    if isinstance(node, ast.Expr):
        return setlabel_call(node.value) is not None
    return (isinstance(node, ast.With) and len(node.items) == 1
            and node.items[0].optional_vars is None
            and setlabel_call(node.items[0].context_expr) is not None)


def prescan(stmts: list[ast.stmt], fname: str,
            fn: 'ir.Function') -> dict[str, 'ir.Block']:
    # 预扫描函数体收集 c.Setlabel（裸语句 / with 两种形态），
    # 预建基本块使 goto 可前向引用。重名标签报错。
    names: list[str] = []
    for stmt in stmts:
        for sub in ast.walk(stmt):
            call = None
            if isinstance(sub, ast.Expr):
                call = setlabel_call(sub.value)
            elif isinstance(sub, ast.With) and len(sub.items) == 1 \
                    and sub.items[0].optional_vars is None:
                call = setlabel_call(sub.items[0].context_expr)
            if call is not None:
                names.append(label_name(call))
    seen: set[str] = set()
    blocks: dict[str, ir.Block] = {}
    for n in names:
        if n in seen:
            raise ValueError(f'{fname}: duplicate label {n!r}')
        seen.add(n)
        blocks[n] = fn.append_basic_block(n)
    return blocks


def _check_func(gen: 'GeneratorLLVM', what: str) -> None:
    if gen.builder is None or not gen.in_func:
        raise ValueError(f'{what} is only supported inside functions')


def define(name: str, gen: 'GeneratorLLVM') -> None:
    # 定位到标签基本块；前块未终止则补 fallthrough 分支
    _check_func(gen, 'c.Setlabel')
    assert gen.builder is not None
    blk = gen.labels[name]
    cur = gen.builder.block
    if cur is not blk and not cur.is_terminated:
        gen.builder.branch(blk)
    gen.builder.position_at_end(blk)


def visit_stmt(node: ast.Expr, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    # 裸语句形态：c.Setlabel("x")（无作用域，纯位置标记）
    call = setlabel_call(node.value)
    assert call is not None
    define(label_name(call), gen)
    return gen


def visit_raise(node: ast.Raise, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    # raise c.Goto("label") -> br label（C goto 等价）
    exc = node.exc
    if node.cause is not None or not (
            isinstance(exc, ast.Call)
            and isinstance(exc.func, ast.Attribute)
            and exc.func.attr == 'Goto'
            and isinstance(exc.func.value, ast.Name)
            and exc.func.value.id == 'c'):
        raise ValueError(
            'unsupported raise: only `raise c.Goto("label")` '
            'is supported')
    name = label_name(exc, 'c.Goto')
    _check_func(gen, 'goto')
    blk = gen.labels.get(name)
    if blk is None:
        raise ValueError(f'undefined label: {name!r}')
    assert gen.builder is not None
    gen.builder.branch(blk)
    return gen
