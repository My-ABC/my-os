import ast
from typing import TYPE_CHECKING

from parse.ctype import c_type
from parse.expr import Expr

if TYPE_CHECKING:
    from generator import GeneratorC


def visit(node: ast.AnnAssign, gen: 'GeneratorC') -> None:
    # xxx: t.CInt32 = expr        ->  int32_t xxx = expr;
    # xxx: t.CPtr | t.CInt32      ->  int32_t* xxx;
    # 仅标量与指针链；数组暂不支持
    ctype = c_type(node.annotation)
    if '[' in ctype:
        raise ValueError('array types not supported yet in declare')
    if not isinstance(node.target, ast.Name):
        raise ValueError('declare target must be a name')

    name = node.target.id
    scope = gen.vars[-1]
    if name in scope:
        # Python 重复注解只是重新赋值；C 重复声明是错误，降级为赋值
        if node.value is not None:
            gen.writer.writeln(
                f'{name} = {Expr.render(node.value, gen)};')
        return
    scope.add(name)

    init = ''
    if node.value is not None:
        init = ' = ' + Expr.render(node.value, gen)
    gen.writer.writeln(f'{ctype} {name}{init};')
