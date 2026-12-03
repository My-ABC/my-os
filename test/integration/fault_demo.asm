bits 32

section .elf.demo progbits alloc nowrite

global fault_demo_start
global fault_demo_end

; Assembled three times with -D FAULT_MODE=N at distinct vaddrs so the
; images can coexist in the shared address space:
;   0 = stack.elf  : grow the user stack to force demand mapping, then halt
;   1 = faultu.elf : print a marker, then touch an unregistered user address
;   2 = faultp.elf : print a marker, then write to its own read-only code page
;   3 = oom.elf    : exhaust the user heap, then grow the stack until demand mapping fails
;   4 = heapu.elf  : write to a never-allocated heap VA; must be killed (R11-P1-3)
%ifndef FAULT_MODE
%define FAULT_MODE 0
%endif

; Loaded from file offset 0x100, so a label's runtime address is
; label + VBASE where VBASE = LOAD_ADDR - 0x100.
%define LOAD_ADDR (0x00600000 + FAULT_MODE * 0x2000)
%define VBASE (LOAD_ADDR - 0x100)

%define SYS_IO       1
%define SYS_MEMORY   3
%define IO_WRITE     1
%define MEMORY_MALLOC 1
%define MEMORY_FREE   4

fault_demo_start:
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
    dd fault_demo_end - fault_demo_code
    dd fault_demo_end - fault_demo_code
    dd 5
    dd 0x1000

    times 0x100 - ($ - fault_demo_start) db 0
fault_demo_code:
%if FAULT_MODE = 0
    mov esi, esp
    mov edi, esp
    sub edi, 0x6000
.touch:
    mov dword [edi], 0x51515151
    add edi, 0x1000
    cmp edi, esi
    jb .touch
    mov eax, (SYS_IO << 8) | IO_WRITE
    mov ecx, stack_ok + VBASE
    int 0x80
%elif FAULT_MODE = 1
    mov eax, (SYS_IO << 8) | IO_WRITE
    mov ecx, unmapped_msg + VBASE
    int 0x80
    mov eax, [0x80000000]
%elif FAULT_MODE = 2
    mov eax, (SYS_IO << 8) | IO_WRITE
    mov ecx, prot_msg + VBASE
    int 0x80
    mov dword [fault_demo_code + VBASE], 0
%elif FAULT_MODE = 3
    mov eax, (SYS_IO << 8) | IO_WRITE
    mov ecx, oom_msg + VBASE
    int 0x80
    ; Drain physical memory through the global user heap. Large blocks go
    ; first; once they fail, 4 KiB blocks shrink the remainder to at most
    ; one free page. Blocks are intentionally leaked: heap memory is not
    ; reclaimed when a process dies.
    mov ecx, 0x00100000
.big:
    mov eax, (SYS_MEMORY << 8) | MEMORY_MALLOC
    int 0x80
    test eax, eax
    jnz .big
    mov ecx, 0x00001000
.small:
    mov eax, (SYS_MEMORY << 8) | MEMORY_MALLOC
    int 0x80
    test eax, eax
    jnz .small
    ; Grow the stack into untouched pages: every store below the
    ; mapped region is a permitted demand-map fault. With the PMM
    ; drained the handler must kill this process (OOM) instead of
    ; mapping the page. (Unallocated heap VAs are no longer
    ; demand-mappable at all — see heapu.elf / R11-P1-3.)
    mov edi, esp
    and edi, ~0xFFF
    sub edi, 0x1000
    mov ebp, esp
    sub ebp, 0x6000        ; stay well inside the 32 KiB stack window
.touch:
    cmp edi, ebp
    jb .halt
    mov dword [edi], 0x4F4F4D21
    sub edi, 0x1000
    jmp .touch
%elif FAULT_MODE = 4
    mov eax, (SYS_IO << 8) | IO_WRITE
    mov ecx, heapu_msg + VBASE
    int 0x80
    ; malloc one page and prove it is writable, then free it.
    ; user_free unmaps every page of the block — first page included —
    ; so the stale-pointer write below must fault and kill the process
    ; instead of silently succeeding (freed-page UAF, R11-P1-3 follow-up).
    mov ecx, 0x1000
    mov eax, (SYS_MEMORY << 8) | MEMORY_MALLOC
    int 0x80
    test eax, eax
    jz .halt
    push eax                        ; save ptr on the user stack
    mov dword [eax], 0x4C495645     ; live write must succeed
    mov ecx, eax
    mov eax, (SYS_MEMORY << 8) | MEMORY_FREE
    int 0x80
    mov ecx, [esp]                  ; reload ptr (esp survives int 0x80)
    mov dword [ecx], 0x44454144     ; UAF write to freed page 0 -> kill
%else
    ; Heap free-list metadata moved to kernel memory (P1-7), so the
    ; forged-`next` kernel panic demo is no longer expressible here;
    ; the panic path is covered by the KERNEL_PAGEFAULT_DEMO build.
    %error "unknown FAULT_MODE"
%endif
.halt:
    jmp .halt

stack_ok:     db "STACK-OK", 10, 0
unmapped_msg: db "UNMAPPED-NEXT", 10, 0
prot_msg:     db "PROT-NEXT", 10, 0
oom_msg:      db "OOM-NEXT", 10, 0
heapu_msg:    db "HEAPU-NEXT", 10, 0

    times 0x200 - ($ - fault_demo_start) db 0
fault_demo_end:
