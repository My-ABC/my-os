import ast
import writer

class GeneratorC(ast.NodeVisitor):
    def __init__(self):
        self.c_code = ""
        self.writer = writer.Writer()

    def update(self):
        self.c_code = self.writer.get

    def get(self):
        self.update()
        return self.c_code