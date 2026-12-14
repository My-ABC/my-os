# ATA PIO 驱动（对标原 src/drivers/ata.c）。
# ATA_* 寄存器/命令宏由 include/drivers/ata.pyi 提供（合并进本模块）；
# inb/outb/inw/outw 走 io.pyi extern（io.c 仍为 C/asm）；
# serial_* 走 serial.pyi extern（serial.c 未迁移）。
import t, c
import io
from drivers.serial import serial_print, serial_print_dec, serial_putchar

if t.TYPE_CHECKING:
    # ATA_* 宏由同名 ata.pyi 提供（.pyi+.py 合并）；
    # 此处仅为 Pylance 补声明，p2l 转译期跳过本块。
    ATA_REG_DATA: c.Define
    ATA_REG_ERROR: c.Define
    ATA_REG_SECCOUNT: c.Define
    ATA_REG_LBA0: c.Define
    ATA_REG_LBA1: c.Define
    ATA_REG_LBA2: c.Define
    ATA_REG_HDDEVSEL: c.Define
    ATA_REG_STATUS: c.Define
    ATA_REG_COMMAND: c.Define
    ATA_STATUS_ERR: c.Define
    ATA_STATUS_DRQ: c.Define
    ATA_STATUS_BSY: c.Define
    ATA_CMD_READ_SECTORS: c.Define
    ATA_CMD_WRITE_SECTORS: c.Define
    ATA_CMD_IDENTIFY: c.Define

# static uint32_t g_sector_count：internal linkage
g_sector_count: c.Static[t.CUInt32] = 0


@c.Static
def ata_wait_400ns() -> t.CVoid:
    i: t.CInt32
    for i in range(4):
        c.cast[t.CVoid](io.inb(ATA_REG_STATUS))


@c.Static
def ata_wait_bsy_clear() -> t.CInt32:
    i: t.CUInt32
    status: t.CUInt8
    for i in range(100000):
        status = io.inb(ATA_REG_STATUS)
        if (status & ATA_STATUS_BSY) == 0:
            if (status & ATA_STATUS_ERR) == 0:
                return 1
            return 0
    return 0


@c.Static
def ata_wait_drq() -> t.CInt32:
    i: t.CUInt32
    status: t.CUInt8
    for i in range(100000):
        status = io.inb(ATA_REG_STATUS)
        if (status & ATA_STATUS_ERR) != 0:
            return 0
        if (status & ATA_STATUS_BSY) == 0 \
                and (status & ATA_STATUS_DRQ) != 0:
            return 1
    return 0


@c.Static
def ata_lba28_setup(lba: t.CUInt32, count: t.CUInt32) -> t.CVoid:
    io.outb(ATA_REG_HDDEVSEL,
            c.cast[t.CUInt8](0xE0 | ((lba >> 24) & 0x0F)))
    ata_wait_400ns()
    io.outb(ATA_REG_ERROR, 0)
    io.outb(ATA_REG_SECCOUNT, c.cast[t.CUInt8](count))
    io.outb(ATA_REG_LBA0, c.cast[t.CUInt8](lba))
    io.outb(ATA_REG_LBA1, c.cast[t.CUInt8](lba >> 8))
    io.outb(ATA_REG_LBA2, c.cast[t.CUInt8](lba >> 16))


def ata_init() -> t.CInt32:
    identify: t.CArrayN[t.CUInt16, 256]
    status: t.CUInt8
    i: t.CUInt32

    g_sector_count = 0
    io.outb(ATA_REG_HDDEVSEL, 0xA0)
    ata_wait_400ns()
    io.outb(ATA_REG_COMMAND, ATA_CMD_IDENTIFY)

    status = io.inb(ATA_REG_STATUS)
    if status == 0:
        return 0
    if ata_wait_bsy_clear() == 0:
        return 0
    if ata_wait_drq() == 0:
        return 0

    for i in range(256):
        identify[i] = io.inw(ATA_REG_DATA)

    g_sector_count = identify[60] \
        | (c.cast[t.CUInt32](identify[61]) << 16)
    if g_sector_count == 0:
        g_sector_count = 0
        return 0

    serial_print("[ATA] Primary master detected, sectors=")
    serial_print_dec(g_sector_count)
    serial_putchar('\n')
    return 1


def ata_read_sectors(lba: t.CUInt32, count: t.CUInt32,
                     buffer: t.CPtr) -> t.CInt32:
    # LBA28 只编码 28 位：ata_lba28_setup 把 (lba>>24)&0xF 掩进
    # 设备/头寄存器，lba >= 2^28 会静默回绕到低扇区（含写入）。
    # 先界检整个范围再碰硬件。（减法形式避免 lba+count 回绕。）
    out: t.CPtr[t.CUInt16]
    sector: t.CUInt32
    word: t.CUInt32

    if buffer == 0 or count == 0 or count > 255 \
            or lba >= 0x10000000 or count > 0x10000000 - lba \
            or (g_sector_count != 0
                and lba + count < lba):
        return -1
    if g_sector_count != 0 \
            and (lba >= g_sector_count
                 or count > g_sector_count - lba):
        return -1

    ata_lba28_setup(lba, count)
    c.cast[t.CVoid](ata_wait_bsy_clear())
    io.outb(ATA_REG_COMMAND, ATA_CMD_READ_SECTORS)

    out = c.cast[t.CPtr[t.CUInt16]](buffer)
    sector = 0
    while sector < count:
        if ata_wait_drq() == 0:
            return -1
        word = 0
        while word < 256:
            out[sector * 256 + word] = io.inw(ATA_REG_DATA)
            word += 1
        ata_wait_400ns()
        sector += 1
    return 0


def ata_write_sectors(lba: t.CUInt32, count: t.CUInt32,
                      buffer: t.CPtr) -> t.CInt32:
    # 与 ata_read_sectors 相同的 LBA28 上限：越界写会被掩码后的
    # 设备/头寄存器静默重定向到低扇区。
    input: t.CPtr[t.CUInt16]
    sector: t.CUInt32
    word: t.CUInt32

    if buffer == 0 or count == 0 or count > 255 \
            or lba >= 0x10000000 or count > 0x10000000 - lba \
            or (g_sector_count != 0
                and (lba >= g_sector_count
                     or count > g_sector_count - lba)):
        return -1

    ata_lba28_setup(lba, count)
    c.cast[t.CVoid](ata_wait_bsy_clear())
    io.outb(ATA_REG_COMMAND, ATA_CMD_WRITE_SECTORS)

    input = c.cast[t.CPtr[t.CUInt16]](buffer)
    sector = 0
    while sector < count:
        if ata_wait_drq() == 0:
            return -1
        word = 0
        while word < 256:
            io.outw(ATA_REG_DATA, input[sector * 256 + word])
            word += 1
        ata_wait_400ns()
        sector += 1
    if ata_wait_bsy_clear() == 0:
        return -1
    return 0


def ata_sector_count() -> t.CUInt32:
    return g_sector_count
