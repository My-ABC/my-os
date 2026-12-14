# p2l 存根：对标 mini-libc/include/errno.h。
# errno 定义在 errno.py；E* 宏经同名 .pyi+.py 合并供 errno.py 自身使用，
# 消费者经 from errno import EINVAL / errno.EINVAL 获得。
import t, c

errno: t.CInt32

EPERM: c.Define = 1
ENOENT: c.Define = 2
ESRCH: c.Define = 3
EINTR: c.Define = 4
EIO: c.Define = 5
ENXIO: c.Define = 6
E2BIG: c.Define = 7
ENOEXEC: c.Define = 8
EBADF: c.Define = 9
ECHILD: c.Define = 10
EAGAIN: c.Define = 11
ENOMEM: c.Define = 12
EACCES: c.Define = 13
EFAULT: c.Define = 14
ENOTBLK: c.Define = 15
EBUSY: c.Define = 16
EEXIST: c.Define = 17
EXDEV: c.Define = 18
ENODEV: c.Define = 19
ENOTDIR: c.Define = 20
EISDIR: c.Define = 21
EINVAL: c.Define = 22
ENFILE: c.Define = 23
EMFILE: c.Define = 24
ENOTTY: c.Define = 25
ETXTBSY: c.Define = 26
EFBIG: c.Define = 27
ENOSPC: c.Define = 28
ESPIPE: c.Define = 29
EROFS: c.Define = 30
EMLINK: c.Define = 31
EPIPE: c.Define = 32
EDOM: c.Define = 33
ERANGE: c.Define = 34
EDEADLK: c.Define = 35
ENAMETOOLONG: c.Define = 36
ENOLCK: c.Define = 37
ENOSYS: c.Define = 38
ENOTEMPTY: c.Define = 39
