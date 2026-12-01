bits 32

section .elf.demo progbits alloc nowrite

global tramp_demo_start
global tramp_demo_end

; Crafted ELF whose only PT_LOAD sits on the sigreturn trampoline page
; (0x00900000). elf32_load must reject it with -9 and print
; "[ELF] Refusing to load segment overlapping sigreturn trampoline"
; instead of the misleading schedule/map failure.

%define LOAD_ADDR 0x00900000
%define VBASE (LOAD_ADDR - 0x100)

tramp_demo_start:
    db 0x7F, "ELF", 1, 1, 1, 0
    times 8 db 0
    dw 2
    dw 3
    dd 1
    dd LOAD_ADDR
    dd 52
    dd 0
    dd 0
    dw 52
    dw 32
    dw 1
    dw 0
    dw 0
    dw 0

    dd 1
    dd 0x100
    dd LOAD_ADDR
    dd LOAD_ADDR
    dd tramp_demo_end - tramp_demo_code
    dd tramp_demo_end - tramp_demo_code
    dd 7
    dd 0x1000

    times 0x100 - ($ - tramp_demo_start) db 0
tramp_demo_code:
    jmp $

    times 0x400 - ($ - tramp_demo_start) db 0
tramp_demo_end:
