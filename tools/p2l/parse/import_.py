import ast
from typing import TYPE_CHECKING

from parse import importfrom

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def visit(node: ast.Import, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    # import m [as x]：绑定名 = asname 或顶层包名（a.b -> 'a'）。
    # 本地 m.py 存在时注册 'x.name' 限定导出（typed extern）；
    # 否则仅登记模块名，m.f() 属性调用剥前缀走 ext_decl。
    for a in node.names:
        bound = a.asname or a.name.split('.')[0]
        gen.imports.add(bound)
        # 裸点分 import a.b 绑定的是顶层包 'a'，a.f 并不存在
        # （a.b.f 需包结构，暂不支持）——只给 asname 或单段名注册
        if a.asname or '.' not in a.name:
            path = importfrom._find_module(a.name, gen)
            if path is not None:
                importfrom._register_module(bound, path, gen)
    return gen
