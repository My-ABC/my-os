# p2l 存根：对标原 include/drivers/pic.h —— 8259A PIC 声明。
# 只提供声明，不生成 LLVM IR。.py 实现存在时本文件不参与解析，
# 保留作接口契约/文档；头文件原件已归档于 oldc.tar.gz 内 oldc/include/drivers/。
import t, c

PIC1_COMMAND: c.Define = 0x20
PIC1_DATA: c.Define = 0x21
PIC2_COMMAND: c.Define = 0xA0
PIC2_DATA: c.Define = 0xA1
PIC_EOI: c.Define = 0x20


def pic_remap() -> t.CVoid: ...
def pic_set_mask(irq: t.CUInt8) -> t.CVoid: ...
def pic_clear_mask(irq: t.CUInt8) -> t.CVoid: ...
def pic_send_eoi(irq: t.CUInt8) -> t.CVoid: ...
