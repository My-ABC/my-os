import t, c
import stdio # type: ignore

true: c.Define = 1
false: c.Define = 0

def main() -> t.CInt32:
    x: t.CInt32
    y: t.CInt32

    ptr: t.CInt32 | t.CPtr = c.getadr(x)
    ptr[0] = 10 # 同等于 c.getval(ptr) = 10

    stdio.printf("Input x, y: \n")
    stdio.scanf("%d %d", c.byref(x), c.byref(y))

    with c.scope():
        z: t.CInt32 = x + y

    z: t.CInt32 = x - y

    if z > 0:
        stdio.printf("x - y = %d is positive.\n", z)
    else:
        stdio.printf("x - y = %d is negative or zero.\n", z)

    a: t.CInt32
    b: t.CInt32
    stdio.printf("Input a,b: \n")
    stdio.scanf("%d %d", c.byref(a), c.byref(b))

    if a < x - y < b:
        stdio.printf("a < x - y < b is true.\n")
    else:
        stdio.printf("a < x - y < b is false.\n")

    return 0