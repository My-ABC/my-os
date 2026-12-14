# p2l 存根：对标原 include/drivers/pit.h —— i8253 PIT 声明。
# 只提供声明，不生成 LLVM IR。.py 实现存在时本文件不参与解析，
# 保留作接口契约/文档；头文件原件已归档于 oldc.tar.gz 内 oldc/include/drivers/。
import t, c

PIT_FREQUENCY: c.Define = 100
PIT_CHANNEL0: c.Define = 0x40
PIT_COMMAND: c.Define = 0x43
PIT_BASE_FREQ: c.Define = 1193182


def pit_init(hz: t.CUInt32) -> t.CVoid: ...
def pit_ticks() -> t.CUInt32: ...
def pit_tick() -> t.CVoid: ...
