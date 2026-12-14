# mini-libc string：内存/字符串函数。
# 对标原 mini-libc/src/string.c。
# void* -> t.CPtr；unsigned char* -> t.CPtr[t.CUInt8]；char* -> t.CCharPtr；
# size_t -> t.CUInt32。指针 < 无内建，memmove 用 cast 到 u32 比地址。
import t, c


def memcpy(dst: t.CPtr, src: t.CPtr, n: t.CUInt32) -> t.CPtr:
    d: t.CPtr[t.CUInt8] = c.cast[t.CPtr[t.CUInt8]](dst)
    s: t.CPtr[t.CUInt8] = c.cast[t.CPtr[t.CUInt8]](src)
    i: t.CUInt32 = 0
    while i < n:
        d[i] = s[i]
        i += 1
    return dst


def memmove(dst: t.CPtr, src: t.CPtr, n: t.CUInt32) -> t.CPtr:
    d: t.CPtr[t.CUInt8] = c.cast[t.CPtr[t.CUInt8]](dst)
    s: t.CPtr[t.CUInt8] = c.cast[t.CPtr[t.CUInt8]](src)
    i: t.CUInt32 = 0
    if c.cast[t.CUInt32](d) < c.cast[t.CUInt32](s):
        while i < n:
            d[i] = s[i]
            i += 1
    else:
        i = n
        while i > 0:
            i -= 1
            d[i] = s[i]
    return dst


def memset(dst: t.CPtr, ch: t.CInt32, n: t.CUInt32) -> t.CPtr:
    d: t.CPtr[t.CUInt8] = c.cast[t.CPtr[t.CUInt8]](dst)
    i: t.CUInt32 = 0
    while i < n:
        d[i] = c.cast[t.CUInt8](ch)
        i += 1
    return dst


def memcmp(a: t.CPtr, b: t.CPtr, n: t.CUInt32) -> t.CInt32:
    x: t.CPtr[t.CUInt8] = c.cast[t.CPtr[t.CUInt8]](a)
    y: t.CPtr[t.CUInt8] = c.cast[t.CPtr[t.CUInt8]](b)
    i: t.CUInt32 = 0
    while i < n:
        if x[i] != y[i]:
            return c.cast[t.CUInt8](x[i]) - c.cast[t.CUInt8](y[i])
        i += 1
    return 0


def strlen(s: t.CCharPtr) -> t.CUInt32:
    n: t.CUInt32 = 0
    while s[n] != 0:
        n += 1
    return n


def strcmp(a: t.CCharPtr, b: t.CCharPtr) -> t.CInt32:
    while c.getval(a) != 0 and c.getval(a) == c.getval(b):
        a += 1
        b += 1
    return c.cast[t.CUInt8](c.getval(a)) \
        - c.cast[t.CUInt8](c.getval(b))


def strncmp(a: t.CCharPtr, b: t.CCharPtr, n: t.CUInt32) -> t.CInt32:
    i: t.CUInt32 = 0
    while i < n:
        if a[i] != b[i] or a[i] == 0:
            return c.cast[t.CUInt8](a[i]) \
                - c.cast[t.CUInt8](b[i])
        i += 1
    return 0


def strcpy(dst: t.CCharPtr, src: t.CCharPtr) -> t.CCharPtr:
    d: t.CCharPtr = dst
    while src[0] != 0:
        d[0] = src[0]
        d += 1
        src += 1
    d[0] = 0
    return dst


def strncpy(dst: t.CCharPtr, src: t.CCharPtr,
            n: t.CUInt32) -> t.CCharPtr:
    d: t.CCharPtr = dst
    i: t.CUInt32 = 0
    while i < n and src[i] != 0:
        d[i] = src[i]
        i += 1
    while i < n:
        d[i] = 0
        i += 1
    return dst


def strcat(dst: t.CCharPtr, src: t.CCharPtr) -> t.CCharPtr:
    d: t.CCharPtr = dst + strlen(dst)
    while src[0] != 0:
        d[0] = src[0]
        d += 1
        src += 1
    d[0] = 0
    return dst


def strncat(dst: t.CCharPtr, src: t.CCharPtr,
            n: t.CUInt32) -> t.CCharPtr:
    d: t.CCharPtr = dst + strlen(dst)
    i: t.CUInt32 = 0
    while i < n and src[i] != 0:
        d[i] = src[i]
        i += 1
    d[i] = 0
    return dst


def strchr(s: t.CCharPtr, ch: t.CInt32) -> t.CCharPtr:
    while True:
        if c.getval(s) == c.cast[t.CInt8](ch):
            return s
        if c.getval(s) == 0:
            return 0
        s += 1


def strrchr(s: t.CCharPtr, ch: t.CInt32) -> t.CCharPtr:
    last: t.CCharPtr = 0
    while True:
        if c.getval(s) == c.cast[t.CInt8](ch):
            last = s
        if c.getval(s) == 0:
            return last
        s += 1


def strstr(haystack: t.CCharPtr,
           needle: t.CCharPtr) -> t.CCharPtr:
    nlen: t.CUInt32 = strlen(needle)
    if nlen == 0:
        return haystack
    while c.getval(haystack) != 0:
        i: t.CUInt32 = 0
        while i < nlen and c.getval(haystack + i) \
                == c.getval(needle + i):
            i += 1
        if i == nlen:
            return haystack
        haystack += 1
    return 0
