# p2l 存根：对标 mini-libc/include/sys/syscall.h。
# syscall0-3 实现在 syscall.S（C 侧），.pyi 只提供声明。
# 类型映射：unsigned -> t.CUInt32，int -> t.CInt32。
import t, c

SYS_IO: c.Define = 1
SYS_TIME: c.Define = 2
SYS_MEMORY: c.Define = 3
SYS_POWER: c.Define = 4
SYS_PROCESS: c.Define = 5
SYS_FS: c.Define = 6
SYS_SIG: c.Define = 7

IO_WRITE: c.Define = 1
IO_GETCHAR: c.Define = 2
IO_READ: c.Define = 3
IO_CLEAR: c.Define = 4
IO_CURSOR_GET: c.Define = 5
IO_CURSOR_SET: c.Define = 6
IO_CONSOLE_INFO: c.Define = 7
IO_GETCHAR_NB: c.Define = 8
IO_CURSOR_HIDE: c.Define = 9
IO_CURSOR_SHOW: c.Define = 10
IO_SCREEN_SAVE: c.Define = 11
IO_SCREEN_RESTORE: c.Define = 12
IO_ECHO_SET: c.Define = 13
IO_SCREEN_PRESERVE: c.Define = 14
IO_WRITE_ERR: c.Define = 15

TIME_GET: c.Define = 1
TIME_TO: c.Define = 2
TIME_SLEEP: c.Define = 3

MEMORY_MALLOC: c.Define = 1
MEMORY_CALLOC: c.Define = 2
MEMORY_REALLOC: c.Define = 3
MEMORY_FREE: c.Define = 4

PWR_SHUTDOWN: c.Define = 1
PWR_REBOOT: c.Define = 2

PROC_GETPID: c.Define = 1
PROC_EXIT: c.Define = 2
PROC_YIELD: c.Define = 3
PROC_LIST: c.Define = 4
PROC_SET_FG: c.Define = 5
PROC_EXEC: c.Define = 6
PROC_RUN_DEMO: c.Define = 7
PROC_RUN_USERCODE: c.Define = 8

FS_OPEN: c.Define = 1
FS_CLOSE: c.Define = 2
FS_READ: c.Define = 3
FS_WRITE: c.Define = 4
FS_UNLINK: c.Define = 5
FS_MKDIR: c.Define = 6
FS_RMDIR: c.Define = 7
FS_STAT: c.Define = 8
FS_GETCWD: c.Define = 9
FS_CHDIR: c.Define = 10
FS_RENAME: c.Define = 11
FS_READDIR: c.Define = 12

SIG_KILL: c.Define = 1
SIG_SIGNAL: c.Define = 2
SIG_RETURN: c.Define = 3

SYSFS_O_RDONLY: c.Define = 0
SYSFS_O_RDWR: c.Define = 1

PROC_STATE_UNUSED: c.Define = 0
PROC_STATE_READY: c.Define = 1
PROC_STATE_RUNNING: c.Define = 2
PROC_STATE_DEAD: c.Define = 3

def syscall0(klass: t.CUInt32, op: t.CUInt32) -> t.CInt32: ...
def syscall1(klass: t.CUInt32, op: t.CUInt32, a1: t.CUInt32) -> t.CInt32: ...
def syscall2(klass: t.CUInt32, op: t.CUInt32, a1: t.CUInt32, a2: t.CUInt32) -> t.CInt32: ...
def syscall3(klass: t.CUInt32, op: t.CUInt32, a1: t.CUInt32, a2: t.CUInt32, a3: t.CUInt32) -> t.CInt32: ...
