class macro:
    def __init__(self):
        ...

Define = macro()

# 传引用：c.byref(x) -> &x（仅允许作为函数调用参数）
def byref(x):
    ...

# 解引用：c.getval(p) -> *p（任意表达式位置）
def getval(p):
    ...

# 取地址：c.getadr(x) -> &x（任意表达式位置）
def getadr(x):
    ...