# 中断处理分发（对标原 src/arch/x86/isr_handlers.c）。
# vga/pit/pic/keyboard/vbe 均为 extern 声明（.pyi 存根），
# 实现仍在对应 .c/.py。
import t
from drivers.vga import vga_print_error
from drivers.pit import pit_tick
from drivers.pic import pic_send_eoi
from drivers.keyboard import keyboard_irq
from drivers.vbe import vbe_cursor_tick


def isr_handler(int_no: t.CUInt32) -> t.CVoid:
    vga_print_error("A isr Error")


def irq_handler(int_no: t.CUInt32) -> t.CVoid:
    if int_no == 32:
        pit_tick()
        vbe_cursor_tick()
    elif int_no == 33:
        keyboard_irq()

    pic_send_eoi(int_no - 32)
