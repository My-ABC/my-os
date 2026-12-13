import t, c
import io  # 外部模块：inb/outb 不存在 io.py，剥前缀走 vararg extern

PIT_FREQUENCY: c.Define = 100   # 对标 include/drivers/pit.pyi 的公开接口
PIT_CHANNEL0: c.Define = 0x40
PIT_COMMAND: c.Define = 0x43
PIT_BASE_FREQ: c.Define = 1193182

# static volatile uint32_t ticks = 0：internal linkage + volatile 访存
ticks: c.Static[c.Volatile[t.CUInt32]] = 0


def pit_init(hz: t.CUInt32) -> t.CVoid:
    divisor: t.CUInt32 = PIT_BASE_FREQ / hz

    io.outb(PIT_COMMAND, 0x36)  # 通道 0, 先低后高字节, 方波模式
    io.outb(PIT_CHANNEL0, c.cast[t.CUInt8](divisor & 0xFF))
    io.outb(PIT_CHANNEL0, c.cast[t.CUInt8]((divisor >> 8) & 0xFF))


def pit_ticks() -> t.CUInt32:
    return ticks


def pit_tick() -> t.CVoid:
    ticks += 1
