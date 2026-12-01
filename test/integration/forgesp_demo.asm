bits 32

section .elf.demo progbits alloc nowrite

global forgesp_demo_start
global forgesp_demo_end

; User-space demo for forged useresp signal-delivery rejection.
; Assembled once and loaded from the FAT32 test image as forgesp.elf;
; run with `run forgesp.elf`. Installs a SIGINT handler via SIG_SIGNAL,
; prints FORGESP-ARMED, then moves esp to 0x00100000 — far below the
; process's private stack window — and yields forever. Ctrl+C makes the
; kernel attempt signal delivery through the forged pointer; the
; hardened sig_deliver must refuse the out-of-range frame, kill the
; process, and leave the kernel alive. FORGESP-HANDLED must never print.

%define LOAD_ADDR 0x00700000
%define VBASE (LOAD_ADDR - 0x100)

%define SYS_IO       1
%define SYS_PROCESS  5
%define SYS_SIG      7
%define IO_WRITE     1
%define PROC_EXIT    2
%define PROC_YIELD   3
%define SIG_SIGNAL   2
%define SIGINT       2
%define FORGED_ESP   0x00100000

forgesp_demo_start:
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
    dd forgesp_demo_end - forgesp_demo_code
    dd forgesp_demo_end - forgesp_demo_code
    dd 7
    dd 0x1000

    times 0x100 - ($ - forgesp_demo_start) db 0
forgesp_demo_code:
    ; IO_WRITE "FORGESP-START"
    mov eax, (SYS_IO << 8) | IO_WRITE
    mov ecx, start_msg + VBASE
    int 0x80

    ; SIG_SIGNAL(SIGINT, sig_handler)
    mov eax, (SYS_SIG << 8) | SIG_SIGNAL
    mov ecx, SIGINT
    mov edx, sig_handler + VBASE
    int 0x80
    cmp eax, -1
    je .fail

    ; IO_WRITE "FORGESP-ARMED"
    mov eax, (SYS_IO << 8) | IO_WRITE
    mov ecx, armed_msg + VBASE
    int 0x80

    ; Forge the user stack pointer far outside the private stack
    ; window, then idle in the yield loop (no stack use).
    mov esp, FORGED_ESP
.wait_loop:
    mov eax, (SYS_PROCESS << 8) | PROC_YIELD
    int 0x80
    cmp byte [handled_flag + VBASE], 0
    je .wait_loop

.fail:
    mov eax, (SYS_IO << 8) | IO_WRITE
    mov ecx, fail_msg + VBASE
    int 0x80
    mov eax, (SYS_PROCESS << 8) | PROC_EXIT
    xor ecx, ecx
    int 0x80
.halt:
    jmp .halt

; If delivery were not rejected this would run; it must stay silent.
sig_handler:
    mov byte [handled_flag + VBASE], 1
    mov eax, (SYS_IO << 8) | IO_WRITE
    mov ecx, handled_msg + VBASE
    int 0x80
    ret

start_msg:    db "FORGESP-START", 10, 0
armed_msg:    db "FORGESP-ARMED", 10, 0
handled_msg:  db "FORGESP-HANDLED", 10, 0
fail_msg:     db "FORGESP-FAIL", 10, 0

handled_flag:
    db 0

    times 0x400 - ($ - forgesp_demo_start) db 0
forgesp_demo_end:
