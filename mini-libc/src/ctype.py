# mini-libc ctype：字符分类/大小写。
# 对标原 mini-libc/src/ctype.c。
# 参数名不用 c（与 import c 冲突）；'a' 字符字面量即 i32 常量。
import t, c


@c.Static
def is_alpha(ch: t.CInt32) -> t.CInt32:
    return (ch >= 'a' and ch <= 'z') or (ch >= 'A' and ch <= 'Z')


def isdigit(ch: t.CInt32) -> t.CInt32:
    return ch >= '0' and ch <= '9'


def isalnum(ch: t.CInt32) -> t.CInt32:
    return is_alpha(ch) or isdigit(ch)


def isalpha(ch: t.CInt32) -> t.CInt32:
    return is_alpha(ch)


def isblank(ch: t.CInt32) -> t.CInt32:
    return ch == ' ' or ch == '\t'


def iscntrl(ch: t.CInt32) -> t.CInt32:
    return ch >= 0 and ch < 32


def isgraph(ch: t.CInt32) -> t.CInt32:
    return ch > 32 and ch < 127


def islower(ch: t.CInt32) -> t.CInt32:
    return ch >= 'a' and ch <= 'z'


def isprint(ch: t.CInt32) -> t.CInt32:
    return ch >= 32 and ch < 127


def ispunct(ch: t.CInt32) -> t.CInt32:
    return isgraph(ch) and not isalnum(ch)


def isspace(ch: t.CInt32) -> t.CInt32:
    return ch == ' ' or (ch >= '\t' and ch <= '\r')


def isupper(ch: t.CInt32) -> t.CInt32:
    return ch >= 'A' and ch <= 'Z'


def isxdigit(ch: t.CInt32) -> t.CInt32:
    return isdigit(ch) or (ch >= 'a' and ch <= 'f') \
        or (ch >= 'A' and ch <= 'F')


def toupper(ch: t.CInt32) -> t.CInt32:
    if ch >= 'a' and ch <= 'z':
        return ch - ('a' - 'A')
    return ch


def tolower(ch: t.CInt32) -> t.CInt32:
    if ch >= 'A' and ch <= 'Z':
        return ch + ('a' - 'A')
    return ch
