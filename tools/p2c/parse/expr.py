import ast
from typing import TYPE_CHECKING

from parse import constant

if TYPE_CHECKING:
    from generator import GeneratorC


class Expr:
    """表达式 -> C 字符串。gen 提供 imports 集合（模块前缀剥离用）。"""

    # C 优先级（数值越大越紧）
    BINOP_PREC = {'Mult': 10, 'Div': 10, 'Mod': 10,
                  'Add': 9, 'Sub': 9,
                  'LShift': 8, 'RShift': 8,
                  'BitAnd': 5, 'BitXor': 4, 'BitOr': 3}
    BINOP_MAP = {'Mult': '*', 'Div': '/', 'Mod': '%',
                 'Add': '+', 'Sub': '-',
                 'LShift': '<<', 'RShift': '>>',
                 'BitAnd': '&', 'BitXor': '^', 'BitOr': '|'}
    COMPARE_MAP = {'Lt': '<', 'LtE': '<=', 'Gt': '>', 'GtE': '>=',
                   'Eq': '==', 'NotEq': '!=', 'Is': '==', 'IsNot': '!='}

    @classmethod
    def c_string(cls, s: str) -> str:
        return constant.c_string(s)

    @classmethod
    def render(cls, node: ast.expr, gen: 'GeneratorC') -> str:
        if isinstance(node, ast.Constant):
            return constant.render(node)
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            inner = cls.render(node.operand, gen)
            if isinstance(node.operand, (ast.BinOp, ast.UnaryOp, ast.Compare)):
                inner = f'({inner})'
            return ('-' if isinstance(node.op, ast.USub) else '+') + inner
        if isinstance(node, ast.Call):
            return cls.call_str(node, gen)
        if isinstance(node, ast.Subscript):
            return cls.subscript_str(node, gen)
        if isinstance(node, ast.BinOp):
            return cls.binop_str(node, gen)
        if isinstance(node, ast.Compare):
            return cls.compare_str(node, gen)
        raise ValueError(f'unsupported expr: {ast.dump(node)}')

    @classmethod
    def _node_prec(cls, node: ast.expr) -> int:
        if isinstance(node, ast.BinOp):
            return cls.BINOP_PREC.get(type(node.op).__name__, 0)
        if isinstance(node, ast.Compare):
            return 2
        return 99

    @classmethod
    def binop_str(cls, node: ast.BinOp, gen: 'GeneratorC') -> str:
        # Python 的 // 和 ** 在 C 没有对应运算符，不映射
        name = type(node.op).__name__
        op = cls.BINOP_MAP.get(name)
        if op is None:
            raise ValueError(f'unsupported binop: {ast.dump(node.op)}')
        prec = cls.BINOP_PREC[name]
        left = cls.render(node.left, gen)
        right = cls.render(node.right, gen)
        # 左结合：左子级 < 父级需括号；右子级 <= 父级需括号
        if cls._node_prec(node.left) < prec:
            left = f'({left})'
        if cls._node_prec(node.right) <= prec:
            right = f'({right})'
        return f'{left} {op} {right}'

    @classmethod
    def _cmp_operand(cls, node: ast.expr, gen: 'GeneratorC') -> str:
        s = cls.render(node, gen)
        # C 与 Python 的 & ^ | 和比较优先级顺序相反，BinOp 操作数加括号
        if isinstance(node, ast.BinOp):
            s = f'({s})'
        return s

    @classmethod
    def compare_str(cls, node: ast.Compare, gen: 'GeneratorC') -> str:
        # 链式比较：a < b < c -> a < b && b < c
        # 注意：中间操作数会被计算两次，有副作用的表达式需先赋临时变量
        clauses = []
        left = node.left
        for op, comp in zip(node.ops, node.comparators):
            name = type(op).__name__
            cop = cls.COMPARE_MAP.get(name)
            if cop is None:
                raise ValueError(f'unsupported compare op: {name}')
            clauses.append(
                f'{cls._cmp_operand(left, gen)} {cop} {cls._cmp_operand(comp, gen)}')
            left = comp
        return ' && '.join(clauses)

    # ---- 调用 ----
    # func 形态：Name -> "f"；Attribute(mod.fn) 且 mod ∈ imports -> "fn"
    @classmethod
    def func_name(cls, func: ast.expr, gen: 'GeneratorC') -> str:
        if isinstance(func, ast.Name):
            return func.id
        if (isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id in gen.imports):
            return func.attr
        raise ValueError(f'unsupported call target: {ast.dump(func)}')

    @classmethod
    def subscript_str(cls, node: ast.Subscript, gen: 'GeneratorC') -> str:
        # p[i] -> p[i]（指针/数组下标；切片与多维暂不支持）
        s = node.slice
        if isinstance(s, ast.Tuple) or not isinstance(s, ast.expr):
            raise ValueError(f'unsupported subscript: {ast.dump(node)}')
        return (f'{cls.render(node.value, gen)}'
                f'[{cls.render(s, gen)}]')

    @classmethod
    def _c_attr(cls, func: ast.expr) -> str | None:
        # c.xxx 调用的属性名；非 c. 前缀返回 None
        if (isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id == 'c'):
            return func.attr
        return None

    @classmethod
    def _is_byref(cls, node: ast.expr) -> bool:
        # c.byref(x) 调用节点
        return (isinstance(node, ast.Call)
                and cls._c_attr(node.func) == 'byref')

    @classmethod
    def byref_str(cls, node: ast.Call, gen: 'GeneratorC') -> str:
        # c.byref(x) -> &x（仅允许作为函数调用参数）
        if node.keywords or len(node.args) != 1:
            raise ValueError('c.byref takes exactly one argument')
        arg = cls.render(node.args[0], gen)
        if isinstance(node.args[0], (ast.BinOp, ast.Compare)):
            arg = f'({arg})'
        return f'&{arg}'

    @classmethod
    def call_str(cls, node: ast.Call, gen: 'GeneratorC') -> str:
        if node.keywords:
            raise ValueError('keyword arguments not supported yet')
        cattr = cls._c_attr(node.func)
        if cattr == 'byref':
            raise ValueError('c.byref only allowed as a function argument')
        if cattr in ('getval', 'getadr'):
            # c.getval(p) -> *p；c.getadr(x) -> &x（任意表达式位置）
            if len(node.args) != 1:
                raise ValueError(f'c.{cattr} takes exactly one argument')
            arg = cls.render(node.args[0], gen)
            if isinstance(node.args[0], (ast.BinOp, ast.Compare)):
                arg = f'({arg})'
            return ('*' if cattr == 'getval' else '&') + arg
        name = cls.func_name(node.func, gen)
        args = ', '.join(
            cls.byref_str(a, gen) if cls._is_byref(a) else cls.render(a, gen)
            for a in node.args)
        return f'{name}({args})'
