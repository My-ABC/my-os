# 内核态字符串函数（对标原 src/lib/string.c，include/lib/string.h）。
# size_t -> t.CUInt32；void* -> t.CPtr；char* -> t.CCharPtr。
# *p 解引用用 c.getval(p)/p[0]；指针 < 用 cast 到 u32 比地址。
import t, c


def strcmp(s1: t.CCharPtr, s2: t.CCharPtr) -> t.CInt32:
    while c.getval(s1) != 0 and c.getval(s2) != 0 \
            and c.getval(s1) == c.getval(s2):
        s1 += 1
        s2 += 1
    return c.cast[t.CInt32](c.cast[t.CUInt8](c.getval(s1))) \
        - c.cast[t.CInt32](c.cast[t.CUInt8](c.getval(s2)))


def memcmp(s1: t.CPtr, s2: t.CPtr, n: t.CUInt32) -> t.CInt32:
    a: t.CPtr[t.CUInt8] = c.cast[t.CPtr[t.CUInt8]](s1)
    b: t.CPtr[t.CUInt8] = c.cast[t.CPtr[t.CUInt8]](s2)
    while n > 0:
        n -= 1
        if a[0] != b[0]:
            return c.cast[t.CInt32](a[0]) - c.cast[t.CInt32](b[0])
        a += 1
        b += 1
    return 0


def strlen(s: t.CCharPtr) -> t.CUInt32:
    n: t.CUInt32 = 0
    while s[n] != 0:
        n += 1
    return n


def strchr(s: t.CCharPtr, ch: t.CInt32) -> t.CCharPtr:
    c8: t.CChar = c.cast[t.CChar](ch)
    while c.getval(s) != 0:
        if c.getval(s) == c8:
            return s
        s += 1
    if c.getval(s) == c8:
        return s
    return 0


def strcpy(dest: t.CCharPtr, src: t.CCharPtr) -> t.CCharPtr:
    d: t.CCharPtr = dest
    while src[0] != 0:
        d[0] = src[0]
        d += 1
        src += 1
    d[0] = 0
    return dest


def strncpy(dest: t.CCharPtr, src: t.CCharPtr,
            n: t.CUInt32) -> t.CCharPtr:
    d: t.CCharPtr = dest
    i: t.CUInt32 = 0
    while i < n and src[i] != 0:
        d[i] = src[i]
        i += 1
    while i < n:
        d[i] = 0
        i += 1
    return dest


def strcat(dest: t.CCharPtr, src: t.CCharPtr) -> t.CCharPtr:
    d: t.CCharPtr = dest
    while d[0] != 0:
        d += 1
    while src[0] != 0:
        d[0] = src[0]
        d += 1
        src += 1
    d[0] = 0
    return dest


def memcpy(dest: t.CPtr, src: t.CPtr, n: t.CUInt32) -> t.CPtr:
    d: t.CCharPtr = c.cast[t.CCharPtr](dest)
    s: t.CCharPtr = c.cast[t.CCharPtr](src)
    while n > 0:
        n -= 1
        d[0] = s[0]
        d += 1
        s += 1
    return dest


def memmove(dest: t.CPtr, src: t.CPtr, n: t.CUInt32) -> t.CPtr:
    d: t.CCharPtr = c.cast[t.CCharPtr](dest)
    s: t.CCharPtr = c.cast[t.CCharPtr](src)

    if c.cast[t.CUInt32](d) < c.cast[t.CUInt32](s):
        while n > 0:
            n -= 1
            d[0] = s[0]
            d += 1
            s += 1
    else:
        d += n
        s += n
        while n > 0:
            n -= 1
            d -= 1
            s -= 1
            d[0] = s[0]
    return dest


def memset(s: t.CPtr, ch: t.CInt32, n: t.CUInt32) -> t.CPtr:
    p: t.CPtr[t.CUInt8] = c.cast[t.CPtr[t.CUInt8]](s)
    c8: t.CUInt8 = c.cast[t.CUInt8](ch)
    while n > 0:
        n -= 1
        p[0] = c8
        p += 1
    return s
