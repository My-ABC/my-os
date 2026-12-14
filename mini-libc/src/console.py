# mini-libc console：终端 IO syscall 包装。
# 对标原 mini-libc/src/console.c；SYS_IO/IO_* 由 sys/syscall.pyi 提供。
import t, c
from sys.syscall import (syscall0, syscall2,
                         SYS_IO, IO_GETCHAR, IO_CLEAR,
                         IO_CURSOR_GET, IO_CURSOR_SET,
                         IO_CONSOLE_INFO, IO_CURSOR_HIDE,
                         IO_CURSOR_SHOW, IO_SCREEN_SAVE,
                         IO_SCREEN_RESTORE, IO_ECHO_SET,
                         IO_SCREEN_PRESERVE)


def con_getchar() -> t.CInt32:
    c: t.CInt32 = syscall0(SYS_IO, IO_GETCHAR)
    return c if c > 0 else -1


def con_clear() -> t.CVoid:
    syscall0(SYS_IO, IO_CLEAR)


def con_cursor_get(row: t.CPtr[t.CUInt16],
                   col: t.CPtr[t.CUInt16]) -> t.CInt32:
    if row == 0 or col == 0:
        return -1
    rc: t.CUInt32 = syscall0(SYS_IO, IO_CURSOR_GET)
    row[0] = c.cast[t.CUInt16](rc >> 16)
    col[0] = c.cast[t.CUInt16](rc)
    return 0


def con_cursor_set(row: t.CUInt16, col: t.CUInt16) -> t.CInt32:
    return 0 if syscall2(SYS_IO, IO_CURSOR_SET, row, col) == 0 else -1


def con_cursor_hide() -> t.CInt32:
    return 0 if syscall0(SYS_IO, IO_CURSOR_HIDE) == 0 else -1


def con_cursor_show() -> t.CInt32:
    return 0 if syscall0(SYS_IO, IO_CURSOR_SHOW) == 0 else -1


def con_size(rows: t.CPtr[t.CUInt16],
             cols: t.CPtr[t.CUInt16]) -> t.CInt32:
    if rows == 0 or cols == 0:
        return -1
    rc: t.CUInt32 = syscall0(SYS_IO, IO_CONSOLE_INFO)
    rows[0] = c.cast[t.CUInt16](rc >> 16)
    cols[0] = c.cast[t.CUInt16](rc)
    return 0


# con_save_screen/con_restore_screen：内核按 vt 保存/恢复屏幕快照，
# 进程拿到前台时自动刷新，shell 只在重新获得控制台时需要 restore。
def con_save_screen() -> t.CInt32:
    return 0 if syscall0(SYS_IO, IO_SCREEN_SAVE) == 0 else -1


def con_restore_screen() -> t.CInt32:
    return 0 if syscall0(SYS_IO, IO_SCREEN_RESTORE) == 0 else -1


# con_echo：行输入回显开关（IO_READ/scanf/fgets），on=0 即 vim 式
# raw 输入；按进程生效，默认开。
def con_echo(on: t.CInt32) -> t.CInt32:
    return 0 if syscall2(SYS_IO, IO_ECHO_SET, on, 0) == 0 else -1


# con_screen_preserve：on=1（默认）退出时保留最终帧；on=0 恢复进程
# 拿到前台时的快照（全屏程序回滚显示）。
def con_screen_preserve(on: t.CInt32) -> t.CInt32:
    return 0 if syscall2(SYS_IO, IO_SCREEN_PRESERVE, on, 0) == 0 else -1
