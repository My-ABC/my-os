# p2l 存根：对标 include/constant.h —— 语言级与内存布局常量。
# 只提供声明，不生成 LLVM IR；c.Define 只接受整型字面量，
# 宏引用宏（如 USER_SPACE_END = KERNEL_VIRT_BASE）需展开写字面量。
import c

true: c.Define = 1
false: c.Define = 0
NULL: c.Define = 0          # 用法同 C：p == NULL；与 Python None 等价
                            # （None 本就 lower 成 i32 0，指针比较自动转 null）

# 通用内存布局：低 3GB 用户空间，高 1GB 内核空间
KERNEL_PHYS_BASE: c.Define = 0x00100000
KERNEL_VIRT_BASE: c.Define = 0xC0000000
USER_SPACE_END: c.Define = 0xC0000000
KERNEL_SPACE_BASE: c.Define = 0xC0000000

# 页大小（4KB）
PAGE_SIZE: c.Define = 4096

# 内核高半区内存布局：堆 -> FB 区 -> KMAP 临时映射窗口
KERNEL_HEAP_START: c.Define = 0xD0000000
KERNEL_HEAP_END: c.Define = 0xE0000000
KMAP_BASE: c.Define = 0xF0000000
