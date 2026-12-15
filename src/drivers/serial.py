# 串口驱动（对标原 src/drivers/serial.c）。
# SERIAL_COM1/COM3 宏由 include/drivers/serial.pyi 提供（合并进本模块）；
# inb/outb 走 io.pyi extern（io.c 仍为 C/asm）。
import t, c
import io

if t.TYPE_CHECKING:
    # SERIAL_COM1/COM3 由同名 serial.pyi 提供（.pyi+.py 合并）；
    # 此处仅为 Pylance 补声明，p2l 转译期跳过本块。
    SERIAL_COM1: c.Define
    SERIAL_COM3: c.Define

SERIAL_TX_TIMEOUT: c.Define = 0x100000

serial3_tx_timeout_warned: c.Static[t.CInt32] = 0


def serial_init() -> t.CVoid:
    io.outb(SERIAL_COM1 + 1, 0x00)  # 关闭中断
    io.outb(SERIAL_COM1 + 3, 0x80)  # 打开波特率除数锁存
    io.outb(SERIAL_COM1 + 0, 0x03)  # 除数低字节: 38400 baud
    io.outb(SERIAL_COM1 + 1, 0x00)  # 除数高字节
    io.outb(SERIAL_COM1 + 3, 0x03)  # 8 位数据, 无校验, 1 位停止位
    io.outb(SERIAL_COM1 + 2, 0xC7)  # 启用 FIFO, 清空, 14 字节阈值
    io.outb(SERIAL_COM1 + 4, 0x0B)  # IRQ 使能, RTS/DSR 置位

    io.outb(SERIAL_COM3 + 1, 0x00)
    io.outb(SERIAL_COM3 + 3, 0x80)
    io.outb(SERIAL_COM3 + 0, 0x03)
    io.outb(SERIAL_COM3 + 1, 0x00)
    io.outb(SERIAL_COM3 + 3, 0x03)
    io.outb(SERIAL_COM3 + 2, 0xC7)
    io.outb(SERIAL_COM3 + 4, 0x0B)


@c.Static
def serial_tx_wait(lsr_port: t.CUInt16) -> t.CInt32:
    # 有界 LSR 等待：UART 缺失不能挂死内核。~1M 次端口读远超
    # 38400 baud 下任何 FIFO 排空时间。返回 1=THR 就绪，0=超时。
    i: t.CUInt32 = 0
    while i < SERIAL_TX_TIMEOUT:
        if io.inb(lsr_port) & 0x20:
            return 1
        i += 1
    return 0


def serial_putchar(ch: t.CChar) -> t.CVoid:
    if ch == 10:                      # '\n'
        serial_putchar(13)            # '\r'
    if serial_tx_wait(SERIAL_COM1 + 5) == 0:
        return
    io.outb(SERIAL_COM1, ch)


def serial3_putchar(ch: t.CChar) -> t.CVoid:
    if ch == 10:                      # '\n'
        ch = 13                       # '\r'
        if serial_tx_wait(SERIAL_COM3 + 5) == 0:
            raise c.Goto("dropped")
        io.outb(SERIAL_COM3, ch)
        ch = 10                       # '\n'
    if serial_tx_wait(SERIAL_COM3 + 5) == 0:
        raise c.Goto("dropped")
    io.outb(SERIAL_COM3, ch)
    return
    c.Setlabel("dropped")
    if serial3_tx_timeout_warned == 0:
        serial3_tx_timeout_warned = 1
        serial_print("[SER] COM3 TX timeout, output dropped\n")


def serial3_print(s: t.CCharPtr) -> t.CVoid:
    i: t.CInt32 = 0
    while s[i] != 0:
        serial3_putchar(s[i])
        i += 1


def serial_print(s: t.CCharPtr) -> t.CVoid:
    i: t.CInt32 = 0
    while s[i] != 0:
        serial_putchar(s[i])
        i += 1


def serial_flush() -> t.CVoid:
    # LSR bit 6 (TEMT)：发送保持寄存器与 FIFO 全空——队列内容已真正
    # 离开 UART。断电前调用，避免诊断输出在行中被截断。
    i: t.CUInt32 = 0
    while i < SERIAL_TX_TIMEOUT:
        if io.inb(SERIAL_COM1 + 5) & 0x40:
            return
        i += 1


def serial_print_hex(num: t.CUInt32) -> t.CVoid:
    serial_print("0x")
    i: t.CInt32 = 28
    while i >= 0:
        serial_putchar("0123456789ABCDEF"[(num >> i) & 0xF])
        i -= 4


def serial_print_dec(num: t.CUInt32) -> t.CVoid:
    buffer: t.CArrayN[t.CChar, 12]
    i: t.CInt32 = 0

    if num == 0:
        serial_putchar(48)            # '0'
        return

    while num > 0:
        buffer[i] = 48 + num % 10     # '0' + digit
        i += 1
        num = num / 10

    while i > 0:
        i -= 1
        serial_putchar(buffer[i])


@c.Static
def serial_is_data_available() -> t.CInt32:
    return io.inb(SERIAL_COM1 + 5) & 0x01  # LSR bit 0：数据就绪


def serial_getchar() -> t.CInt32:
    if serial_is_data_available() == 0:
        return -1                     # 无数据可读
    return io.inb(SERIAL_COM1)
