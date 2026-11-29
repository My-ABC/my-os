; MyOS bootloader — 硬盘 MBR 两级引导
;
; 镜像布局（bootloader.bin = 2048 字节 = 扇区 0-3）：
;   扇区 0      : stage1（本文件 offset 0，MBR 加载到 0x7C00，DL=0x80）
;   扇区 1-3    : stage2（本文件 offset 512，CHS 读到 0x7E00）
;   文件尾 4B   : kernel_size（字节数，Makefile 生成 boot.img 时 patch）
;   LBA 2048+   : 内核 raw binary（objcopy -O binary），读到 0x100000
;
; 盘号不硬编码：BIOS 跳 MBR 时 DL = 启动盘，stage1 存到 0x510，
; stage2 的 int13 AH=41h/42h 与 AH=02h 全部使用它。
;
; 注意：int13 EDD 的 DAP 是 seg:off 16:16，缓冲区线性地址上限约
; 0x10FFEF，无法直接写 0x100000+。因此内核分块读到低内存 bounce
; buffer（0x10000），再用 flat-real-mode 的 32 位 rep movsb 拷到高位。
; （EDD AH=41h/42h 仅硬盘支持；SeaBIOS 软盘无 EDD，软盘路径不可行——
;   QEMU 软盘最大 2.88MB，内核 raw > 5MB。）

BITS 16
ORG 0x7C00

; ================= stage 1 =================

start:
    cli
    cld
    xor ax, ax
    mov ds, ax
    mov es, ax
    mov ss, ax
    mov sp, 0x7C00
    ; BIOS 跳 MBR 时 DL = 启动盘号（硬盘为 0x80）。先保存，
    ; 后续 int13 一律用它——串口初始化会覆盖 dx。
    mov [0x510], dl

    ; COM1 初始化
    mov dx, 0x3F8 + 1
    mov al, 0x00
    out dx, al
    mov dx, 0x3F8 + 3
    mov al, 0x80
    out dx, al
    mov dx, 0x3F8
    mov al, 0x01
    out dx, al
    mov dx, 0x3F8 + 1
    mov al, 0x00
    out dx, al
    mov dx, 0x3F8 + 3
    mov al, 0x03
    out dx, al
    mov dx, 0x3F8 + 2
    mov al, 0xC7
    out dx, al

    ; 'A'
    mov dx, 0x3F8 + 5
.wait_a:
    in al, dx
    test al, 0x20
    jz .wait_a
    mov dx, 0x3F8
    mov al, 'A'
    out dx, al

    ; A20
    in al, 0x92
    or al, 0x02
    and al, 0xFE
    out 0x92, al

    ; 验证 A20：先把 [0] 写成哨兵值，排除 IVT 首字节恰好为 0x5A 的误判
    mov ax, 0
    mov ds, ax
    mov byte [0x0000], 0xAA
    mov ax, 0xFFFF
    mov ds, ax
    mov si, 0x0010
    mov byte [si], 0x5A
    xor ax, ax
    mov ds, ax
    cmp byte [0x0000], 0x5A
    je .a20_off

    ; 'B'
    mov dx, 0x3F8 + 5
.wait_b:
    in al, dx
    test al, 0x20
    jz .wait_b
    mov dx, 0x3F8
    mov al, 'B'
    out dx, al

    ; 加载 stage2：int13 AH=02h CHS 读 3 个扇区
    ; LBA1-3 = 磁道0 磁头0 扇区2-4（首磁道几何与盘容量无关）
    ; ES:BX = 0:0x7E00，3*512=1536 字节，止于 0x83FF 不跨 64K
    mov ah, 0x02
    mov al, 0x03
    mov ch, 0x00
    mov cl, 0x02
    mov dh, 0x00
    mov dl, [0x510]          ; BIOS 给的启动盘号（HDD MBR = 0x80）
    mov bx, 0x7E00
    int 0x13
    jc .load_fail
    jmp stage2

.load_fail:
    mov dx, 0x3F8 + 5
.wait_x:
    in al, dx
    test al, 0x20
    jz .wait_x
    mov dx, 0x3F8
    mov al, 'X'
    out dx, al
    jmp .hang

.a20_off:
    mov dx, 0x3F8 + 5
.wait_y:
    in al, dx
    test al, 0x20
    jz .wait_y
    mov dx, 0x3F8
    mov al, 'X'
    out dx, al
    jmp .hang

.hang:
    hlt
    jmp .hang

times 510-($ - $$) db 0
dw 0xAA55
times 512-($ - $$) db 0

; ================= stage 2（文件 offset 512 = 物理 0x7E00）=================
;
; 内存布局（均避开 stage2 代码 0x7E00-0x83FF 与栈 0x7C00）：
;   0x500       : EDD DAP（16 字节）
;   0x83FC      : kernel_size（本镜像尾 4 字节，Makefile patch）
;   0x9000      : E820 原始缓冲（32*24）
;   0x9800      : Multiboot mmap 转换结果（32*24）
;   0xA000      : Multiboot info（64 字节）
;   0x10000     : EDD bounce buffer（每次最多 127 扇区 = 65024 字节）

stage2:
    ; E820：BIOS 中断 15h EAX=0xE820 收集物理内存图
    mov di, 0x9000
    xor ebx, ebx
    xor bp, bp
.e820:
    mov eax, 0xE820
    mov edx, 0x534D4150
    mov ecx, 24
    int 0x15
    jc .e820_done
    cmp eax, 0x534D4150
    jne .e820_done
    add di, 24
    inc bp
    cmp bp, 32
    jae .e820_done
    test ebx, ebx
    jz .e820_done
    jmp .e820
.e820_done:

    ; 'C'
    mov dx, 0x3F8 + 5
.wait_c:
    in al, dx
    test al, 0x20
    jz .wait_c
    mov dx, 0x3F8
    mov al, 'C'
    out dx, al

    ; E820 → Multiboot mmap 格式到 0x9800
    mov si, 0x9000
    mov di, 0x9800
    mov cx, bp
.convert:
    mov dword [di], 20
    mov eax, [si]
    mov [di+4], eax
    mov eax, [si+4]
    mov [di+8], eax
    mov eax, [si+8]
    mov [di+12], eax
    mov eax, [si+12]
    mov [di+16], eax
    mov eax, [si+16]
    mov [di+20], eax
    add si, 24
    add di, 24
    loop .convert

    ; 填 Multiboot info 到 0xA000
    mov dword [0xA000], 0x41
    mov dword [0xA004], 640
    mov dword [0xA008], 0x10000
    movzx eax, bp
    imul eax, 24
    mov [0xA02C], eax          ; mmap_length
    mov dword [0xA030], 0x9800 ; mmap_addr

    ; EDD 支持检查：int13 AH=41h BX=0x55AA → BX=0xAA55
    mov ah, 0x41
    mov bx, 0x55AA
    xor dx, dx
    mov dl, [0x510]
    int 0x13
    jc fail
    cmp bx, 0xAA55
    jne fail

    ; DAP @0x500：size=16, count 在 [0x502], off:seg=[0x504]:[0x506], LBA=[0x508]
    mov word [0x500], 16
    mov byte [0x501], 0
    mov word [0x504], 0
    mov word [0x506], 0x1000    ; 0x1000:0 = 线性 0x10000（bounce）
    mov dword [0x50C], 0        ; LBA 高 32 位

    ; kernel 大小：镜像尾 4 字节（文件 offset 2044 → 物理 0x83FC）
    mov eax, [0x83FC]
    test eax, eax
    jz fail
    add eax, 511
    shr eax, 9                  ; 字节数 → 扇区数（向上取整）
    mov ebx, eax                ; 剩余扇区
    cmp ebx, 16384              ; 上限 8 MiB
    ja fail
    mov edi, 0x100000           ; 目标物理地址
    mov dword [0x508], 2048     ; 起始 LBA
    cld

.read_loop:
    test ebx, ebx
    jz .loaded
    mov ecx, ebx
    cmp ecx, 127
    jbe .cnt_ok
    mov ecx, 127
.cnt_ok:
    mov [0x502], cx             ; DAP 扇区数
    call edd_read
    jc fail
    add [0x508], ecx            ; DAP LBA += 本次扇区数（64 位）
    adc dword [0x50C], 0
    ; 拷贝 ecx*512 字节：bounce 0x10000 → edi（flat real mode 32 位寻址）
    mov eax, ecx
    shl ecx, 9
    mov esi, 0x10000
    a32 rep movsb
    sub ebx, eax
    jmp .read_loop

.loaded:
    ; 'F'：内核读完，准备切保护模式
    mov dx, 0x3F8 + 5
.wait_f:
    in al, dx
    test al, 0x20
    jz .wait_f
    mov dx, 0x3F8
    mov al, 'F'
    out dx, al

    ; 保护模式
    cli
    lgdt [gdt_desc]
    mov eax, cr0
    or eax, 1
    mov cr0, eax
    jmp 0x08:pm_entry

; EDD 扩展读：DS:SI → DAP，DL=驱动器。保持调用方全部寄存器，
; CF=0 成功 / CF=1 失败（AH=状态）。
edd_read:
    push eax
    push ecx
    push edx
    push esi
    push edi
    push ebx
    push ds
    push es
    xor ax, ax
    mov ds, ax
    mov es, ax
    mov si, 0x500
    mov ah, 0x42
    mov dl, [0x510]          ; 启动盘号（stage1 存于 0x510）
    int 0x13
    jc .err
    cmp ah, 0
    jne .err
    pop es
    pop ds
    pop ebx
    pop edi
    pop esi
    pop edx
    pop ecx
    pop eax
    ret
.err:
    pop es
    pop ds
    pop ebx
    pop edi
    pop esi
    pop edx
    pop ecx
    pop eax
    stc
    ret

fail:
    mov dx, 0x3F8 + 5
.wait_x2:
    in al, dx
    test al, 0x20
    jz .wait_x2
    mov dx, 0x3F8
    mov al, 'X'
    out dx, al
    cli
.hang32:
    hlt
    jmp .hang32

BITS 32
pm_entry:
    mov ax, 0x10
    mov ds, ax
    mov es, ax
    mov fs, ax
    mov gs, ax
    mov ss, ax
    mov esp, 0x90000
    ; 'E'
    mov dx, 0x3F8 + 5
.wait_e:
    in al, dx
    test al, 0x20
    jz .wait_e
    mov dx, 0x3F8
    mov al, 'E'
    out dx, al

%ifndef START_ADDR
%define START_ADDR 0x101000
%endif

    ; 跳内核：eax = Multiboot magic，ebx = info 指针
    mov eax, 0x2BADB002
    mov ebx, 0xA000
    jmp START_ADDR

BITS 16
gdt_start:
    dq 0
gdt_code:
    dw 0xFFFF, 0x0000
    db 0x00, 0x9A, 0xCF, 0x00
gdt_data:
    dw 0xFFFF, 0x0000
    db 0x00, 0x92, 0xCF, 0x00
gdt_end:
gdt_desc:
    dw gdt_end - gdt_start - 1
    dd gdt_start

times 2044-($ - $$) db 0
dd 0                        ; kernel_size 占位，Makefile 生成镜像时写入
