import ast
import writer

from parse import functiondef

class GeneratorC(ast.NodeVisitor):
    def __init__(self):
        self.c_code = ""
        self.writer = writer.Writer()

    def update(self):
        self.c_code = self.writer.get # 不能加括号，get是property

    def get(self):
        self.update()
        return self.c_code

    def visit_FunctionDef(self, node: ast.FunctionDef) -> 'GeneratorC':
        functiondef.visit(node, self)
        return self