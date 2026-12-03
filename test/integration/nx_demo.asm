bits 32

section .elf.demo progbits alloc nowrite

global nx_demo_start
global nx_demo_end

; User-space NX demonstration for R11-P1-4. Assembled once and loaded
; from the FAT32 test image as nxdemo.elf; run with `run nxdemo.elf`.
;
; vuln() has a 64-byte stack buffer and memcpy()s a 72-byte payload
; over it: shellcode + NOP sled in the first 64 bytes, then saved ebp
; and the return address are overwritten with the buffer's own runtime
; address. `ret` therefore lands on the stack and executes the
; shellcode, which IO_WRITEs "[HACKED] Stack Executed!" and exits. On a
; kernel with NX enabled for user pages this instead kills the process
; with a page fault and the marker never appears.
;
; The copy length is exactly 72 (buf[64] + saved ebp + ret addr): the
; process stack is only USER_STACK_SIZE=32KiB with its top page at
; 0x810000, and buf sits ~72 bytes below that boundary, so a longer
; copy would fault on the unmapped page above the stack instead of
; demonstrating the overwrite.
;
; NOTE: test/integration ELFs are hand-assembled flat ELF32 binaries
; (nasm -f bin) — there is no C->ELF path wired into this harness.

%define LOAD_ADDR 0x00860000
%define VBASE (LOAD_ADDR - 0x100)

%define SYS_IO       1
%define SYS_PROCESS  5
%define IO_WRITE     1
%define PROC_EXIT    2

nx_demo_start:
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
    dd nx_demo_end - nx_demo_code
    dd nx_demo_end - nx_demo_code
    dd 7
    dd 0x1000

    times 0x100 - ($ - nx_demo_start) db 0
nx_demo_code:
    cld

    ; IO_WRITE "NXDEMO-ARMED"
    mov eax, (SYS_IO << 8) | IO_WRITE
    mov ecx, armed_msg + VBASE
    int 0x80

    call vuln

    ; Only reached if the overwritten return address did NOT hijack
    ; control (e.g. NX killed the frame differently) — report it.
    mov eax, (SYS_IO << 8) | IO_WRITE
    mov ecx, survived_msg + VBASE
    int 0x80

    mov eax, (SYS_PROCESS << 8) | PROC_EXIT
    xor ecx, ecx
    int 0x80
.halt:
    jmp .halt

; ------------------------------------------------------------------
; vuln: 64-byte stack buffer, memcpy of a 72-byte payload.
; Layout after `push ebp; mov ebp,esp; sub esp,64`:
;   [esp .. esp+63]  buf
;   [ebp]            saved ebp      <- payload[64..67]
;   [ebp+4]          return address <- payload[68..71]
; Both dwords are patched at runtime with the buffer address, so `ret`
; jumps back to buf[0] = shellcode.
; ------------------------------------------------------------------
vuln:
    push ebp
    mov ebp, esp
    sub esp, 64                 ; buf = esp
    mov eax, esp                ; runtime address of buf

    ; Patch payload[64..71] (saved ebp + return address) with buf addr.
    mov edi, payload + VBASE + 64
    mov dword [edi], eax
    mov dword [edi + 4], eax

    ; memcpy(buf, payload, 72): overwrites saved ebp and ret addr.
    ; 72 is the minimum that reaches the return slot and stays inside
    ; the stack's top page (see header comment).
    mov esi, payload + VBASE
    mov edi, esp                ; dest = buf
    mov ecx, 72
    rep movsb

    mov esp, ebp
    pop ebp
    ret                         ; -> sprayed buf address -> shellcode

; ------------------------------------------------------------------
; payload: shellcode at offset 0 (executes when ret lands on buf),
; NOP sled up to offset 64, then 8 bytes patched at runtime with the
; buffer address (saved ebp + return address).
; ------------------------------------------------------------------
payload:
    ; --- position-independent shellcode -----------------------------
    jmp short lstr
lback:
    pop ecx                     ; ecx = address of the string below
    mov eax, (SYS_IO << 8) | IO_WRITE
    int 0x80
    mov eax, (SYS_PROCESS << 8) | PROC_EXIT
    xor ecx, ecx
    int 0x80
lstr:
    call lback                  ; pushes string address
    db "[HACKED] Stack Executed!", 0
    ; --- NOP sled up to offset 64 ------------------------------------
    times 64-($ - payload) nop
    ; --- sled area: overwritten at runtime with buf address ---------
    times 72-($ - payload) db 0
payload_end:

armed_msg:    db "NXDEMO-ARMED", 13, 10, 0
survived_msg: db "NXDEMO-SURVIVED", 13, 10, 0

nx_demo_end:
