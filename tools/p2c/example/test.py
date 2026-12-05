import t, c
import stdio # type: ignore

true: c.Define = 1
false: c.Define = 0

def main() -> t.CInt32:
    x: t.CInt32
    y: t.CInt32

    ptr: t.CInt32 | t.CPtr = c.getadr(x)
    ptr[0] = 10 # 同等于 c.getval(ptr) = 10

    stdio.scanf("%d %d", c.byref(x), c.byref(y))

    with c.scope():
        z: t.CInt32 = x + y

    z: t.CInt32 = x - y

    stdio.printf("Hello, World!. %d", z)
    return 0