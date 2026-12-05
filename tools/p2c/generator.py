import ast
import writer

from parse import assign, declare, define_, exprstmt, functiondef, import_, module, return_, with_

class GeneratorC(ast.NodeVisitor):
    def __init__(self):
        self.c_code = ""
        self.writer = writer.Writer()
        self.imports: set[str] = set()   # import xxx 记录的模块名
        self.vars: list[set[str]] = [set()]  # 作用域栈，[0] 为全局；防 C 重复声明
        self._last_lineno: int | None = None  # 上一条语句的结束行，保留空行用

    def gap(self, node: ast.AST) -> None:
        # 语句前补空行：与上一语句行距 - 1
        first = node.lineno  # type: ignore[attr-defined]
        if self._last_lineno is not None:
            for _ in range(max(0, first - self._last_lineno - 1)):
                self.writer.writeln()
        self._last_lineno = first

    def mark(self, node: ast.AST) -> None:
        # 语句访问后推进行号游标到语句末尾（不产生输出的语句也要推进）
        self._last_lineno = node.end_lineno or node.lineno  # type: ignore[attr-defined]

    def stmt(self, node: ast.stmt) -> None:
        self.gap(node)
        self.visit(node)
        self.mark(node)

    def update(self):
        self.c_code = self.writer.get # 不能加括号，get是property

    def get(self):
        self.update()
        return self.c_code

    def visit_Module(self, node: ast.Module) -> 'GeneratorC':
        module.visit(node, self)
        return self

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

    def visit_AnnAssign(self, node: ast.AnnAssign) -> 'GeneratorC':
        ann = node.annotation
        if isinstance(ann, ast.Attribute) and ann.attr == 'Define':
            define_.visit(node, self)
        else:
            declare.visit(node, self)
        return self

    def visit_Assign(self, node: ast.Assign) -> 'GeneratorC':
        assign.visit(node, self)
        return self

    def visit_With(self, node: ast.With) -> 'GeneratorC':
        with_.visit(node, self)
        return self