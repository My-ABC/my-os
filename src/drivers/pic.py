import t, c
import io  # 外部模块：inb/outb 不存在 io.py，剥前缀走 vararg extern

PIC1_COMMAND: c.Define = 0x20
PIC1_DATA: c.Define = 0x21
PIC2_COMMAND: c.Define = 0xA0
PIC2_DATA: c.Define = 0xA1
PIC_EOI: c.Define = 0x20


def pic_remap() -> t.CVoid:
    mask1: t.CUInt8 = io.inb(0x21)
    mask2: t.CUInt8 = io.inb(0xA1)

    io.outb(0x20, 0x11)
    io.outb(0xA0, 0x11)

    io.outb(0x21, 0x20)
    io.outb(0xA1, 0x28)

    io.outb(0x21, 0x04)
    io.outb(0xA1, 0x02)

    io.outb(0x21, 0x01)
    io.outb(0xA1, 0x01)

    io.outb(0x21, mask1)
    io.outb(0xA1, mask2)


def pic_set_mask(irq: t.CUInt8) -> t.CVoid:
    port: t.CUInt16 = PIC1_DATA if irq < 8 else PIC2_DATA
    if irq >= 8:
        irq -= 8
    io.outb(port, io.inb(port) | (1 << irq))


def pic_clear_mask(irq: t.CUInt8) -> t.CVoid:
    port: t.CUInt16 = PIC1_DATA if irq < 8 else PIC2_DATA
    if irq >= 8:
        irq -= 8
    # C: inb(port) & ~(1 << irq)；p2l 无 ~，用 -1 ^ x 等价按位取反
    io.outb(port, io.inb(port) & ((0 - 1) ^ (1 << irq)))


def pic_send_eoi(irq: t.CUInt8) -> t.CVoid:
    if irq >= 8:
        io.outb(PIC2_COMMAND, PIC_EOI)
    io.outb(PIC1_COMMAND, PIC_EOI)
