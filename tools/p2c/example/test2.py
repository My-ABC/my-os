import t, c

true: c.Define = 1
false: c.Define = 0

def main() -> t.CInt32:
    t.printf("Hello, World!. %d %d", true, false)
    return 0