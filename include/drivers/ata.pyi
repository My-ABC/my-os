# p2l 存根：对标 include/drivers/ata.h。
# ATA_* 寄存器/命令宏由本文件提供（.pyi+.py 合并进 ata.py）。
# inb/outb/inw/outw 来自 io.pyi（io.c 仍为 C/asm）。
import t, c

ATA_REG_DATA: c.Define = 0x1F0
ATA_REG_ERROR: c.Define = 0x1F1
ATA_REG_SECCOUNT: c.Define = 0x1F2
ATA_REG_LBA0: c.Define = 0x1F3
ATA_REG_LBA1: c.Define = 0x1F4
ATA_REG_LBA2: c.Define = 0x1F5
ATA_REG_HDDEVSEL: c.Define = 0x1F6
ATA_REG_STATUS: c.Define = 0x1F7
ATA_REG_COMMAND: c.Define = 0x1F7
ATA_STATUS_ERR: c.Define = 0x01
ATA_STATUS_DRQ: c.Define = 0x08
ATA_STATUS_BSY: c.Define = 0x80

ATA_CMD_READ_SECTORS: c.Define = 0x20
ATA_CMD_WRITE_SECTORS: c.Define = 0x30
ATA_CMD_IDENTIFY: c.Define = 0xEC

def ata_init() -> t.CInt32: ...
def ata_read_sectors(lba: t.CUInt32, count: t.CUInt32,
                     buffer: t.CPtr) -> t.CInt32: ...
def ata_write_sectors(lba: t.CUInt32, count: t.CUInt32,
                      buffer: t.CPtr) -> t.CInt32: ...
def ata_sector_count() -> t.CUInt32: ...
