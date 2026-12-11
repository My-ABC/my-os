import t, c
import stdio # type: ignore

true: c.Define = 1
false: c.Define = 0

factor: t.CInt32 = 7

def abs_val(v: t.CInt32) -> t.CInt32:
    if v < 0:
        return -v
    return v

def max_val(a: t.CInt32, b: t.CInt32) -> t.CInt32:
    if a > b:
        return a
    return b

def shadow_demo(factor: t.CInt32) -> t.CInt32:
    return factor + factor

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

    s: t.CInt32 = 0

    sum_c: t.CInt32

    while True:
        stdio.printf("Input sum count: \n")
        stdio.scanf("%d", c.byref(sum_c))

        if sum_c <= 100:
            break
        else:
            stdio.printf("sum count > 100, please input again\n")

    i: t.CInt32 = 0
    while (i < sum_c):
        s += i
        i += 1

    stdio.printf("%d\n", s)

    stdio.printf("abs(z) = %d, max(x,y) = %d\n", abs_val(z), max_val(x, y))
    stdio.printf("shadow_demo(5) = %d, factor = %d\n", shadow_demo(5), factor)
    stdio.printf("sum_to(10) = %d\n", sum_to(10))

    return 0

def sum_to(n: t.CInt32) -> t.CInt32:
    total: t.CInt32 = 0
    i: t.CInt32 = 0
    while i <= n:
        total += i
        i += 1
    return total