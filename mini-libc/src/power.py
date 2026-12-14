# mini-libc power：关机/重启 syscall 包装。
# 对标原 mini-libc/src/power.c；SYS_POWER/PWR_* 由 sys/syscall.pyi 提供。
import t
from sys.syscall import syscall0, SYS_POWER, PWR_SHUTDOWN, PWR_REBOOT


def power_shutdown() -> t.CInt32:
    return 0 if syscall0(SYS_POWER, PWR_SHUTDOWN) == 0 else -1


def power_reboot() -> t.CInt32:
    return 0 if syscall0(SYS_POWER, PWR_REBOOT) == 0 else -1
