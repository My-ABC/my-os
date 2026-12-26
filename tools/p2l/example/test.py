import t, c
import builtin
import stdio # type: ignore

true: c.Define = 1
false: c.Define = 0

factor: t.CInt32 = 7
vslot: t.CPtr              # void* 全局槽
priv_count: c.Static[t.CInt32] = 0   # internal linkage：不导出
pub_count: c.Extern[t.CInt32] = 100  # 显式 external（同默认）
vreg: t.CInt32 | c.Volatile = 0      # volatile：每次访存不优化
kmax: c.Const[t.CInt32] = 42         # const：模块级 -> .rodata
kmask: t.CInt32 | c.Const = 0xFF     # | 链内裸写法等价
ktab: c.Const[t.CArrayN[t.CInt32, 3]] = [5, 6, 7]  # const 数组 -> .rodata
gtab: t.CArrayN[t.CInt32, 10] = [7]  # = {7,0,0,...,0}：给 1 个元素，其余补零

# 函数指针全局（须在 main 之前：模块级变量按顺序处理，无预声明）
fp_g: t.CFunc[t.CInt32, t.CInt32] = double_val
fptab: t.CArrayN[t.CFunc[t.CInt32, t.CInt32], 2] = \
    [double_val, triple_val]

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

def vstore(p: t.CPtr) -> t.CVoid:
    vslot = p

def vload() -> t.CPtr:
    return vslot

def vset(dst: t.CPtr | t.CPtr, v: t.CPtr) -> t.CVoid:
    dst[0] = v             # 经 void** 写 void*

def main() -> t.CInt32:
    x: t.CInt32
    y: t.CInt32

    ptr: t.CInt32 | t.CPtr = c.getadr(x)
    ptr[0] = 10 # 解引用写：等价 *ptr = 10（c.getval 只能读）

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

        if 0 < sum_c <= 100:
            break
        else:
            stdio.printf("sum count must be 1..100, please input again\n")

    i: t.CInt32 = 0
    while (i < sum_c):
        s += i
        i += 1

    stdio.printf("%d\n", s)

    stdio.printf("abs(z) = %d, max(x,y) = %d\n", abs_val(z), max_val(x, y))
    stdio.printf("shadow_demo(5) = %d, factor = %d\n", shadow_demo(5), factor)
    stdio.printf("sum_to(10) = %d\n", sum_to(10))

    # for i in range(...)：正向 + 负 step
    fsum: t.CInt32 = 0
    fi: t.CInt32
    for fi in range(1, sum_c + 1):
        fsum += fi
    stdio.printf("for sum 1..%d = %d\n", sum_c, fsum)

    fsum = 0
    for fi in range(sum_c, 0, -1):
        fsum += fi
    stdio.printf("for rev sum = %d\n", fsum)

    # with c.For(cond, incr)：C for 的 cond/incr 段；init 在前、
    # incr 用 c.right_add/left_add（i++/++i），continue 跳 incr
    ci: t.CInt32 = 0
    csum: t.CInt32 = 0
    with c.For(ci < 5, c.right_add(ci)):
        csum += ci
    stdio.printf("cfor sum 0..4 = %d\n", csum)      # 10
    ci = 0
    cn: t.CInt32 = 0
    with c.For(ci < 10, c.left_add(ci)):
        if ci % 2 == 0:
            continue
        cn += 1
    stdio.printf("cfor odd count = %d\n", cn)      # 5

    # 嵌套 c.For：内层 continue/break 只作用于内层循环
    ni: t.CInt32 = 0
    nj: t.CInt32 = 0
    ntot: t.CInt32 = 0
    with c.For(ni < 3, c.right_add(ni)):
        nj = 0
        with c.For(nj < 5, c.right_add(nj)):
            if nj == 2:
                continue
            if ni == 1 and nj == 4:
                break
            ntot += 1
    stdio.printf("cfor nested tot = %d\n", ntot)   # 11
    # for(;;) 形态：常量 cond + break
    fc: t.CInt32 = 0
    with c.For(1, c.right_add(fc)):
        if fc >= 7:
            break
    stdio.printf("cfor forever fc = %d\n", fc)     # 7

    # 三元 a if c else b：臂可为调用/嵌套
    t1: t.CInt32 = abs_val(z) if z >= 0 else -z
    stdio.printf("ternary abs(z) = %d\n", t1)
    t2: t.CInt32 = 1 if sum_c > 3 else 2 if sum_c > 1 else 3
    stdio.printf("nested ternary = %d\n", t2)
    stdio.printf("max(x,y)+1 = %d\n", (x if x > y else y) + 1)

    # 关键字实参：按名归位，可乱序/混用
    stdio.printf("kw max = %d\n", max_val(b=y, a=x))       # max(10,3)=10
    stdio.printf("kw sum_to = %d\n", sum_to(n=10))         # 55
    stdio.printf("kw mix = %d\n", max_val(x, b=y))         # max(10,3)=10

    # void*：任意指针隐式互转（bitcast）
    xp: t.CInt32 | t.CPtr = c.getadr(x)
    vstore(xp)                          # i32* -> void*
    vq: t.CInt32 | t.CPtr = vload()     # void* -> i32*
    stdio.printf("x via void* = %d\n", c.getval(vq))

    vset(c.getadr(vslot), xp)           # void** 间接写
    vp2: t.CPtr = c.getval(c.getadr(vslot))
    vq2: t.CInt32 | t.CPtr = vp2
    stdio.printf("vslot x = %d\n", c.getval(vq2))

    vstore(0)                           # NULL -> inttoptr
    vn: t.CPtr = vload()
    vni: t.CInt32 = vn                  # void* -> int（ptrtoint）
    stdio.printf("null check = %d\n", vni)

    # is / is not：指针身份比较（p is None 等价 p == null）
    xp2: t.CVoid | t.CPtr = c.getadr(x)
    xp3: t.CVoid | t.CPtr = c.cast[t.CVoid | t.CPtr](0)
    n0: t.CInt32 = 0
    if xp2 is None:
        n0 += 1
    if xp3 is None:
        n0 += 2
    if xp2 is not None:
        n0 += 4
    if xp2 is xp2:
        n0 += 8
    stdio.printf("is none checks = %d\n", n0)   # 14

    # 解引用：c.getval(p) 读 / p[0] 读写 / 指针间拷贝 / 实参
    dp: t.CInt32 | t.CPtr = c.getadr(x)
    dv: t.CInt32 = c.getval(dp)          # 读：等价 dp[0]
    dp[0] = dv + 5                       # 写：解引用赋值（x += 5）
    dq: t.CInt32 | t.CPtr = c.getadr(y)
    dq[0] = c.getval(dp)                 # 指针间拷贝：y = x
    stdio.printf("deref dv=%d x=%d dq=%d\n", dv, c.getval(dp), c.getval(dq))

    # 指针算术：p+n/n+p/p-n 按元素大小 GEP；p-q 得元素个数差
    sp: t.CCharPtr = "ptr-arith"        # char* 别名
    pa: t.CInt32 = c.getval(sp + 1)      # 't' = 116
    pb: t.CInt32 = c.getval(4 + sp)      # 'a' = 97（下标4；'-'在下标3）
    pd: t.CInt32 = sp + 5 - sp           # ptrdiff 链式 = 5
    sp += 5
    pe: t.CInt32 = c.getval(sp)          # 'r' = 114（下标5）
    stdio.printf("parith pa=%d pb=%d pd=%d pe=%d\n", pa, pb, pd, pe)

    # match/switch（C 语义：fallthrough + break + default 位置敏感）
    sw: t.CInt32 = 0
    match 2:
        case 1:
            sw = 10
        case 2 | 3:
            sw = 1
            # 无 break -> fallthrough 到 default
        case _:
            sw += 100
    stdio.printf("match sw=%d\n", sw)      # 2|3 -> 1, 穿到 _ -> 101

    # 字符字面量：'x' -> i32（'a'=97）；"x" 仍是字符串指针
    cl: t.CInt32 = 0
    if 'a' <= 'z' and 'm' == 'm':
        cl = 'Z' - 'A'                     # 25
    if 'x' == 120 and '\t' == 9 and '\0' == 0:
        cl += 100
    one: t.CCharPtr = "q"                  # 双引号 -> char*
    stdio.printf("charlit cl=%d s=%s\n", cl, one)   # 125 q

    # ++/-- 内建：c.left_add=++x、c.right_add=x++、
    # c.left_sub=--x、c.right_sub=x--（返回新/旧值）
    ii: t.CInt32 = 5
    ia: t.CInt32 = c.right_add(ii)         # ii++ -> ia=5, ii=6
    ib: t.CInt32 = c.left_add(ii)          # ++ii -> ib=7, ii=7
    idd: t.CInt32 = c.right_sub(ii)        # ii-- -> idd=7, ii=6
    ie: t.CInt32 = c.left_sub(ii)          # --ii -> ie=5, ii=5
    ip: t.CCharPtr = "wxyz"
    c.right_add(ip)                        # ip++ -> 指向 'x'
    c.left_add(ip)                         # ++ip -> 指向 'y'
    stdio.printf("incdec ia=%d ib=%d idd=%d ie=%d ii=%d ip=%d\n",
                 ia, ib, idd, ie, ii,
                 c.cast[t.CInt32](c.getval(ip)))  # 5 7 7 5 5 121('y')

    # 位运算六件套：<< >> & | ^ ~
    # >> 按左操作数符号分派：有符号 ashr、无符号 lshr
    bw: t.CInt32 = (6 << 2) | (12 >> 1)      # 24 | 6 = 30
    bw = bw & 0b11100                       # 28
    bw = bw ^ 0b01100                       # 16（28^12）
    bw = ~bw                                # ~16 = -17
    neg: t.CInt32 = -8
    sa: t.CInt32 = neg >> 1                 # 算术右移 = -4
    ub: t.CUInt32 = 0x80000000
    la: t.CUInt32 = ub >> 1                 # 逻辑右移 = 0x40000000
    stdio.printf("bitops bw=%d sa=%d la=%d\n", bw, sa, la)  # -17 -4 1073741824

    # 数组：t.CArrayN[T,N] 局部/全局、衰变、指针算术、形参 decay
    arr: t.CArrayN[t.CInt32, 4] = [1, 2, 3, 4]
    arr[1] = 20
    ap: t.CInt32 | t.CPtr = arr          # 数组名衰变为 int*
    stdio.printf("arr %d %d %d %d\n",
                 arr[0], arr[1], arr[3], ap[2])          # 1 20 4 3
    stdio.printf("arrsum %d\n", arr_first_sum(arr))      # 28
    gtab[4] = 50
    stdio.printf("gtab %d %d %d\n", gtab[0], gtab[4], gtab[9])  # 7 50 0

    # 二维数组、行衰变、指针到数组、t.CArray 形参
    mat: t.CArrayN[t.CArrayN[t.CInt32, 2], 2] = [[1, 2], [3, 4]]
    rowp: t.CPtr[t.CArrayN[t.CInt32, 2]] = mat        # int(*)[2]
    rip: t.CPtr[t.CInt32] = rowp                    # 指针互转 bitcast
    mp: t.CPtr[t.CInt32] = mat[1]                    # 行衰变 -> int*
    stdio.printf("mat %d %d %d %d %d %d\n",
                 mat[0][1], mat[1][0], mat[1][1],
                 rip[0] + rip[1] + mp[1], mat_sum(mat),
                 mat[0][0] + mat[1][1])              # 2 3 4 7 10 5

    # 递归 fib：输入 1..10
    fib_n: t.CInt32
    while True:
        stdio.printf("Input fib n (1..10): \n")
        stdio.scanf("%d", c.byref(fib_n))
        if 1 <= fib_n <= 10:
            break
        else:
            stdio.printf("fib n must be 1..10, please input again\n")

    stdio.printf("fib(%d) = %d\n", fib_n, fib(fib_n))

    # c.Static/c.Extern 类型注解版 linkage：模块级全局
    priv_count += 1
    pub_count += 1
    vreg += 1
    stdio.printf("priv=%d pub=%d vreg=%d\n", priv_count, pub_count, vreg)
    stdio.printf("const %d %d %d %d\n", kmax, kmask, ktab[0], ktab[2])  # 42 255 5 7

    # 嵌套 and/or 短路（外层 or 右操作数含 and）：曾生成
    # phi 前驱错误的非法 IR，回归覆盖
    bc: t.CInt32 = bool_combo(1, 0, -1, 2) + bool_combo(0, 0, 1, 1) \
        + bool_combo(-1, -2, -3, -4)
    stdio.printf("boolcombo %d\n", bc)      # 0+1+0 = 1

    # goto/label：裸语句 + with 两种形态，前向/后向跳转
    stdio.printf("goto %d %d %d\n",
                 goto_back(), goto_fwd(), goto_with())  # 10 7 5

    # c.sizeof：编译期常量；类型注解与变量名两种形态
    sztab: t.CArrayN[t.CInt32, 4] = [1, 2, 3, 4]
    stdio.printf("sizeof %d %d %d %d %d %d\n",
                 c.sizeof(t.CInt32), c.sizeof(t.CArrayN[t.CInt32, 4]),
                 c.sizeof(t.CPtr), c.sizeof(sztab), c.sizeof(x),
                 sizeof_arr(sztab))                        # 4 16 4 16 4 4

    # builtin.va：变参函数定义 + va_start/va_arg/va_end/va_copy
    # （va_probe 内部另打印 "va args 30 400 yo"）
    stdio.printf("va ret %d\n", va_probe(7, 30, 400, "yo"))  # 437

    # t.CFunc：函数指针（赋值/形参/返回/数组/间接调用）
    stdio.printf("fp %d %d %d %d %d\n",
                 fp_local(21), fp_g(10), fptab[0](4), fptab[1](4),
                 fp_apply(double_val, 5))                     # 62 20 8 12 10
    stdio.printf("fpret %d %d\n",
                 fp_get(0)(3), fp_get(1)(3))                  # 6 9

    return 0


def double_val(x: t.CInt32) -> t.CInt32:
    return x * 2


def triple_val(x: t.CInt32) -> t.CInt32:
    return x * 3


def fp_local(x: t.CInt32) -> t.CInt32:
    # 局部函数指针 + 全局函数指针混用：fp(x) + fp_g(x//2)
    fp: t.CFunc[t.CInt32, t.CInt32] = double_val
    return fp(x) + fp_g(x // 2)        # fp_local(21) = 42 + 20 = 62


def fp_apply(f: t.CFunc[t.CInt32, t.CInt32],
             x: t.CInt32) -> t.CInt32:
    return f(x)


def fp_get(which: t.CInt32) -> t.CFunc[t.CInt32, t.CInt32]:
    if which == 0:
        return double_val
    return triple_val


def bool_combo(a: t.CInt32, b: t.CInt32,
               c_: t.CInt32, d: t.CInt32) -> t.CInt32:
    if (a > 0 and b > 0) or (c_ > 0 and d > 0):
        return 1
    return 0

def arr_first_sum(a: t.CArrayN[t.CInt32, 4]) -> t.CInt32:
    # 数组形参按 C 规则衰变为 int*：a[i] 即指针下标
    s: t.CInt32 = 0
    i: t.CInt32 = 0
    while i < 4:
        s += a[i]
        i += 1
    return s

def mat_sum(a: t.CArray[t.CInt32]) -> t.CInt32:
    # t.CArray[T] 形参 = T*（对标 C 的 int a[] decay）
    s: t.CInt32 = 0
    i: t.CInt32 = 0
    while i < 4:
        s += a[i]
        i += 1
    return s

def sum_to(n: t.CInt32) -> t.CInt32:
    total: t.CInt32 = 0
    i: t.CInt32 = 0
    while i <= n:
        total += i
        i += 1
    return total

def fib(n: t.CInt32) -> t.CInt32:
    if n <= 1:
        return n
    return fib(n - 1) + fib(n - 2)

def goto_back() -> t.CInt32:
    # 后向 goto（循环）：裸 c.Setlabel 语句形态
    i: t.CInt32 = 0
    c.Setlabel("top")
    i = i + 1
    if i < 10:
        raise c.Goto("top")
    return i

def goto_fwd() -> t.CInt32:
    # 前向 goto：跳到后面定义的标签
    i: t.CInt32 = 1
    if i == 1:
        raise c.Goto("skip")
    i = 99
    c.Setlabel("skip")
    i = i + 6
    return i

def goto_with() -> t.CInt32:
    # with c.Setlabel("x"): 块形态（块体带作用域）
    i: t.CInt32 = 0
    with c.Setlabel("wtop"):
        i = i + 1
        if i < 5:
            raise c.Goto("wtop")
    return i

def sizeof_arr(a: t.CArrayN[t.CInt32, 4]) -> t.CInt32:
    # 形参按 C 规则衰变为 int*：sizeof(a) 是指针大小 4，
    # 不是数组的 16（变量名形态不衰变，形参已在签名处衰变）
    return c.sizeof(a)


def va_probe(first: int, *args) -> t.CInt32:
    # C 变参：*args 标记 ...；va_list = i8* 游标。
    # va_arg 两种等价形态都演示：va_arg(ap, T) 与 va_arg[T](ap)
    ap: builtin.va_list
    ap2: builtin.va_list
    builtin.va_start(ap, first)
    a: int = builtin.va_arg(ap, int)       # ap 读 30，游标 -> 400
    builtin.va_copy(ap2, ap)               # ap2 从 400 起独立游标
    b: int = builtin.va_arg[t.CInt32](ap2) # ap2 读 400
    s: t.CCharPtr = builtin.va_arg(ap2, t.CCharPtr)  # ap2 读 "yo"
    builtin.va_end(ap)
    builtin.va_end(ap2)
    stdio.printf("va args %d %d %s\n", a, b, s)
    return first + a + b