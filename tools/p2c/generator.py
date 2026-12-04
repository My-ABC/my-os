import ast
import writer

from parse import exprstmt, functiondef, import_, return_

class GeneratorC(ast.NodeVisitor):
    def __init__(self):
        self.c_code = ""
        self.writer = writer.Writer()
        self.imports: set[str] = set()   # import xxx 记录的模块名

    def update(self):
        self.c_code = self.writer.get # 不能加括号，get是property

    def get(self):
        self.update()
        return self.c_code

    def visit_FunctionDef(self, node: ast.FunctionDef) -> 'GeneratorC':
        functiondef.visit(node, self)
        return self

    def visit_Return(self, node: ast.Return) -> 'GeneratorC':
        return_.visit(node, self)
        return self

    def visit_Import(self, node: ast.Import) -> 'GeneratorC':
        import_.visit(node, self)
        return self

    def visit_Expr(self, node: ast.Expr) -> 'GeneratorC':
        exprstmt.visit(node, self)
        return self