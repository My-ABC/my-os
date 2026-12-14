# mini-libc signal：信号处理器安装/投递。
# 对标原 mini-libc/src/signal.c。
# sig_t = void(*)(int)：p2l 无函数指针——处理器按 u32 存取
# （signal() 只存不调用），故 sig_t -> t.CUInt32。
# handlers[] 为模块级静态数组；SIG_ERR = -1 位模式 0xFFFFFFFF。
import t, c
from errno import errno, EINVAL, ESRCH
from sys.syscall import syscall2, SYS_SIG, SIG_SIGNAL, SIG_KILL

if t.TYPE_CHECKING:
    # 以下名字由同名 signal.pyi 提供（.pyi+.py 宏合并，p2l 编译期
    # 生效）；此处仅为 Pylance 补声明，p2l 转译期跳过本块。
    SIG_ERR: c.Define
    SIGINT: c.Define
    SIGKILL: c.Define
    SIGCONT: c.Define
    SIGTSTP: c.Define
    NSIG: c.Define

# 已安装处理器的用户态副本，使 signal() 能像 POSIX 那样返回
# 旧 disposition。零初始化 == SIG_DFL。
handlers: c.Static[t.CArrayN[t.CUInt32, NSIG]]


def signal(sig: t.CInt32, func: t.CUInt32) -> t.CUInt32:
    if sig <= 0 or sig >= NSIG or func == SIG_ERR:
        return SIG_ERR
    # 内核：SIGINT/SIGCONT/SIGTSTP 可捕获；SIGKILL 恒致命
    if sig == SIGKILL \
            or (sig != SIGINT and sig != SIGCONT
                and sig != SIGTSTP):
        return SIG_ERR

    old: t.CUInt32 = handlers[sig]
    if syscall2(SYS_SIG, SIG_SIGNAL, sig, func) != 0:
        errno = EINVAL
        return SIG_ERR
    handlers[sig] = func
    return old


def kill(pid: t.CInt32, sig: t.CInt32) -> t.CInt32:
    if sig <= 0 or sig >= NSIG:
        errno = EINVAL
        return -1
    rc: t.CInt32 = syscall2(SYS_SIG, SIG_KILL, pid, sig)
    if rc != 0:
        if sig == SIGINT or sig == SIGKILL or sig == SIGTSTP:
            errno = ESRCH
        else:
            errno = EINVAL
        return -1
    return 0


# raise() 无法迁移：'raise' 是 Python 关键字，p2l 无法以此命名函数。
# 该符号由 mini-libc/src/signal_raise.c（3 行 C 桩）提供，
# 实现同样是 kill(getpid(), sig)。
