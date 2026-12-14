import t, c
import io  # 外部模块：inb/outb 不存在 io.py，剥前缀走 vararg extern

# PIT_FREQUENCY/PIT_CHANNEL0/PIT_COMMAND/PIT_BASE_FREQ 均由
# include/drivers/pit.pyi 提供（同名 .pyi+.py 合并：宏单一事实源
# 在存根，.py 不再重复定义）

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
