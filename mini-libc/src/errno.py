# mini-libc errno：单个全局 lvalue（无 TLS——Ring 3 单线程）。
# 对标原 mini-libc/src/errno.c；E* 宏由 errno.pyi 提供。
import t

errno: t.CInt32
