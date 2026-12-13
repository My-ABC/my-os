# p2l 存根：导出 drivers/pit.c（C 实现）的接口，对标 include/drivers/pit.h。
# 只提供声明，不生成 LLVM IR；符号由 pit.o 在链接期解析。
import t
import c

PIT_FREQUENCY: c.Define = 100

def pit_init(hz: t.CUInt32) -> t.CVoid: ...
def pit_ticks() -> t.CUInt32: ...
def pit_tick() -> t.CVoid: ...
