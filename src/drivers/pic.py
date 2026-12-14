import t, c
import io  # 外部模块：inb/outb 不存在 io.py，剥前缀走 vararg extern

# PIC1_COMMAND/PIC1_DATA/PIC2_COMMAND/PIC2_DATA/PIC_EOI 由
# include/drivers/pic.pyi 提供（同名 .pyi+.py 合并）


def pic_remap() -> t.CVoid:
    mask1: t.CUInt8 = io.inb(PIC1_DATA)
    mask2: t.CUInt8 = io.inb(PIC2_DATA)

    io.outb(PIC1_COMMAND, 0x11)
    io.outb(PIC2_COMMAND, 0x11)

    io.outb(PIC1_DATA, PIC_EOI)
    io.outb(PIC2_DATA, 0x28)

    io.outb(PIC1_DATA, 0x04)
    io.outb(PIC2_DATA, 0x02)

    io.outb(PIC1_DATA, 0x01)
    io.outb(PIC2_DATA, 0x01)

    io.outb(PIC1_DATA, mask1)
    io.outb(PIC2_DATA, mask2)


def pic_set_mask(irq: t.CUInt8) -> t.CVoid:
    port: t.CUInt16 = PIC1_DATA if irq < 8 else PIC2_DATA
    if irq >= 8:
        irq -= 8
    io.outb(port, io.inb(port) | (1 << irq))


def pic_clear_mask(irq: t.CUInt8) -> t.CVoid:
    port: t.CUInt16 = PIC1_DATA if irq < 8 else PIC2_DATA
    if irq >= 8:
        irq -= 8
    io.outb(port, io.inb(port) & ~(1 << irq))


def pic_send_eoi(irq: t.CUInt8) -> t.CVoid:
    if irq >= 8:
        io.outb(PIC2_COMMAND, PIC_EOI)
    io.outb(PIC1_COMMAND, PIC_EOI)
