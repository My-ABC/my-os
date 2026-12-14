# p2l 存根：对标 mini-libc/include/signal.h。
# sig_t = void(*)(int)：p2l 无函数指针，处理器按 u32 存储/透传
# （signal() 只存取不调用），故 sig_t -> t.CUInt32。
# SIG_ERR = (sig_t)-1 -> -1（位模式 0xFFFFFFFF）。
import t, c

SIG_ERR: c.Define = -1
SIG_DFL: c.Define = 0
SIG_IGN: c.Define = 1

SIGINT: c.Define = 2
SIGKILL: c.Define = 9
SIGCONT: c.Define = 18
SIGTSTP: c.Define = 20
NSIG: c.Define = 32

def signal(sig: t.CInt32, func: t.CUInt32) -> t.CUInt32: ...
def kill(pid: t.CInt32, sig: t.CInt32) -> t.CInt32: ...
# raise() 不在此声明：'raise' 是 Python 关键字，.pyi 无法解析；
# 该符号由 mini-libc/src/signal_raise.c（C 桩）提供。
