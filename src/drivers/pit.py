import t, c
import io  # 外部模块：inb/outb 不存在 io.py，剥前缀走 vararg extern

# PIT_FREQUENCY/PIT_CHANNEL0/PIT_COMMAND/PIT_BASE_FREQ 均由
# include/drivers/pit.pyi 提供（同名 .pyi+.py 合并：宏单一事实源
# 在存根，.py 不再重复定义）

if t.TYPE_CHECKING:
    # 同名 .pyi 的 c.Define 宏（合并供 p2l 使用）；
    # 此处仅为 Pylance 补声明，p2l 转译期跳过本块。
    PIT_CHANNEL0: c.Define
    PIT_COMMAND: c.Define
    PIT_BASE_FREQ: c.Define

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
