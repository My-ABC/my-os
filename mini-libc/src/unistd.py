# mini-libc unistd：进程/文件描述符 syscall + fs_* 透传。
# 对标原 mini-libc/src/unistd.c。
# ssize_t/pid_t/off_t -> t.CInt32；size_t -> t.CUInt32；
# CONSOLE_WRITE_MAX -> c.Define 宏（unistd.pyi）。
import t, c
from errno import errno, ENOSYS, EINVAL, EIO, ENOENT
from sys.syscall import (syscall0, syscall1, syscall2,
                         SYS_IO, SYS_PROCESS, IO_READ, IO_WRITE,
                         IO_WRITE_ERR, PROC_GETPID, PROC_EXIT,
                         PROC_YIELD, PROC_EXEC)
from string import memcpy
from fs import (fs_owns_fd, fs_read, fs_write, fs_close, fs_unlink,
                fs_rmdir, fs_chdir, fs_getcwd, fs_stat)

CONSOLE_WRITE_MAX: c.Define = 4096


def _exit(status: t.CInt32) -> t.CVoid:
    # ABI 退出码暂未记录；PROC_EXIT 不应返回，万一返回则自旋
    syscall1(SYS_PROCESS, PROC_EXIT, 0)
    while True:
        pass


def getpid() -> t.CInt32:
    return syscall0(SYS_PROCESS, PROC_GETPID)


def getppid() -> t.CInt32:
    errno = ENOSYS
    return -1


def sched_yield() -> t.CInt32:
    return syscall0(SYS_PROCESS, PROC_YIELD)


def fork() -> t.CInt32:
    errno = ENOSYS
    return -1


def execve(path: t.CCharPtr, argv: t.CPtr,
           envp: t.CPtr) -> t.CInt32:
    # 内核 ABI 只收 path；argv/envp 暂被忽略
    if path == 0:
        errno = EINVAL
        return -1
    return syscall1(SYS_PROCESS, PROC_EXEC, c.cast[t.CUInt32](path))


def read(fd: t.CInt32, buf: t.CPtr,
         count: t.CUInt32) -> t.CInt32:
    if fd == 0 and fs_owns_fd(0) == 0:
        # 控制台 stdin 按行缓冲：IO_READ 返回整行（不含 '\n'，
        # NUL 结尾），至多 count-1 字符。0 表示提交了空行而非
        # EOF。勿与 fgets(stdin)/getchar 混用——共享内核行缓冲。
        if count == 0:
            return 0
        if buf == 0:
            errno = EINVAL
            return -1
        rc: t.CInt32 = syscall2(SYS_IO, IO_READ,
                                c.cast[t.CUInt32](buf), count)
        if rc < 0:
            errno = EIO
            return -1
        return rc
    return fs_read(fd, buf, count)


def write(fd: t.CInt32, buf: t.CPtr,
          count: t.CUInt32) -> t.CInt32:
    if (fd == 1 or fd == 2) and fs_owns_fd(fd) == 0:
        # 控制台输出：IO_WRITE 要求 NUL 结尾字符串，按
        # CONSOLE_WRITE_MAX 分块；内嵌 NUL 会提前截断该块
        # （控制台纯文本）；fd 2 (stderr) 用 IO_WRITE_ERR，
        # 内核给串口镜像加 "[STDERR] " 前缀。
        if count == 0:
            return 0
        if buf == 0:
            errno = EINVAL
            return -1
        op: t.CUInt32 = IO_WRITE_ERR if fd == 2 else IO_WRITE
        p: t.CCharPtr = c.cast[t.CCharPtr](buf)
        done: t.CUInt32 = 0
        while done < count:
            tmp: t.CArrayN[t.CChar, CONSOLE_WRITE_MAX + 1]
            chunk: t.CUInt32 = count - done
            if chunk > CONSOLE_WRITE_MAX:
                chunk = CONSOLE_WRITE_MAX
            memcpy(tmp, p + done, chunk)
            tmp[chunk] = '\0'
            if syscall1(SYS_IO, op,
                        c.cast[t.CUInt32](tmp)) != 0:
                errno = EIO
                return c.cast[t.CInt32](done) if done != 0 else -1
            done += chunk
        return c.cast[t.CInt32](count)
    return fs_write(fd, buf, count)


def close(fd: t.CInt32) -> t.CInt32:
    return fs_close(fd)


def unlink(path: t.CCharPtr) -> t.CInt32:
    return fs_unlink(path)


def rmdir(path: t.CCharPtr) -> t.CInt32:
    return fs_rmdir(path)


def chdir(path: t.CCharPtr) -> t.CInt32:
    return fs_chdir(path)


def getcwd(buf: t.CCharPtr, size: t.CUInt32) -> t.CCharPtr:
    if buf == 0 or size == 0:
        errno = EINVAL
        return 0
    if fs_getcwd(buf, size) >= 0:
        return buf
    return 0


def access(path: t.CCharPtr, mode: t.CInt32) -> t.CInt32:
    # 只有存在性（F_OK）有意义
    st: t.CInt32 = fs_stat(path)
    if st == -2 or st >= 0:   # -2 = 目录：存在
        return 0
    errno = ENOENT
    return -1


def lseek(fd: t.CInt32, offset: t.CInt32,
          whence: t.CInt32) -> t.CInt32:
    errno = ENOSYS
    return -1
