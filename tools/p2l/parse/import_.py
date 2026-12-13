import ast
from typing import TYPE_CHECKING

from parse import importfrom

if TYPE_CHECKING:
    from generator import GeneratorLLVM


def visit(node: ast.Import, gen: 'GeneratorLLVM') -> 'GeneratorLLVM':
    # import m [as x] / import a.b.c：
    #   asname      -> 绑定 asname，注册该模块全部导出为 'x.name'
    #   裸 a.b.c     -> 绑定顶层 'a'，并把 'a'、'a.b'、'a.b.c' 各前缀
    #                  解析注册（a.f / a.b.g / a.b.c.h 均可用，
    #                  对应 Python 的包属性链）
    # 本地文件不存在时仅登记模块名，m.f() 属性调用剥前缀走 ext_decl。
    for a in node.names:
        if a.asname:
            bound = a.asname
            gen.imports.add(bound)
            path = importfrom._find_module(a.name, gen)
            if path is not None:
                importfrom._register_module(
                    bound, path, gen,
                    stub=importfrom._find_stub(a.name, gen))
            continue
        parts = a.name.split('.')
        gen.imports.add(parts[0])
        for i in range(1, len(parts) + 1):
            prefix = '.'.join(parts[:i])
            path = importfrom._find_module(prefix, gen)
            if path is not None:
                importfrom._register_module(
                    prefix, path, gen,
                    stub=importfrom._find_stub(prefix, gen))
    return gen
