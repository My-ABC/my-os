# p2l 存根：对标 mini-libc/include/stddef.h。
# NULL -> i32 0；与指针比较时 p2l 按 (T*)0 转换。
# size_t/ptrdiff_t 是 typedef，p2l 无别名机制——直接用
# t.CUInt32 / t.CInt32；offsetof 依赖 struct，暂不支持。
import t, c

NULL: c.Define = 0
