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
; buffer（0x10000），再由 pm_copy 切入保护模式用 rep movsd 拷到高位
; （实模式段上限 64 KiB，a32 rep movsb 会触发段界限异常 -> triple fault）。
; （EDD AH=41h/42h 仅硬盘支持；SeaBIOS 软盘无 EDD，软盘路径不可行——
;   QEMU 软盘最大 2.88MB，内核 raw > 5MB。）

BITS 16
ORG 0x7C00

; ================= stage 1 =================

start:
    ; 归一化 CS=0x0000：BIOS 可能以 0x0000:0x7C00 或 0x07C0:0x0000
    ; 进入 MBR。far jump 强制 CS=0、IP=ORG 绝对地址，之后所有
    ; ORG 标签/IP 相对跳转都按统一基址工作。
    jmp 0x0000:normalized
normalized:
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

    ; 串口就绪
    mov si, msg_s1_ok
    call puts

    ; 保存盘号并打印
    mov si, msg_drive
    call puts
    movzx eax, byte [0x510]
    call puthex
    mov si, msg_nl
    call puts

    ; 加载 stage2：int13 AH=02h CHS 读 3 个扇区
    ; LBA1-3 = 磁道0 磁头0 扇区2-4（首磁道几何与盘容量无关）
    ; ES:BX = 0:0x7E00，3*512=1536 字节，止于 0x83FF 不跨 64K
    mov si, msg_ld2
    call puts
    mov ah, 0x02
    mov al, 0x03
    mov ch, 0x00
    mov cl, 0x02
    mov dh, 0x00
    mov dl, [0x510]          ; BIOS 给的启动盘号（HDD MBR = 0x80）
    mov bx, 0x7E00
    int 0x13
    jc .load_fail
    xor ax, ax
    mov ds, ax
    mov si, msg_ld2_ok
    call puts
    jmp stage2

.load_fail:
    xor ax, ax
    mov ds, ax
    mov si, msg_fail
    call puts
    jmp .hang

.hang:
    hlt
    jmp .hang

; ================= 串口打印例程（stage1/2 共用，DS=0）=================
;
; 约定：ser_putc 保留 ax/dx；puts 用 DS:SI=NUL 结尾串，返回时 si 越过结尾；
; puthex/putdec 保留除标志位外的全部寄存器。

ser_putc:                       ; al = 字符
    push dx
    push ax
    mov dx, 0x3F8 + 5
.sp_wait:
    in al, dx
    test al, 0x20
    jz .sp_wait
    pop ax
    mov dx, 0x3F8
    out dx, al
    pop dx
    ret

puts:                           ; DS:SI = 字符串
    lodsb
    test al, al
    jz .puts_done
    call ser_putc
    jmp puts
.puts_done:
    ret

putcrlf:
    mov si, msg_crlf
    jmp puts

puthex:                         ; eax -> "0x%08x"
    push eax
    push ecx
    push edx
    push ebx
    push si
    mov ebx, eax
    mov si, msg_hexpfx
    call puts
    mov ecx, 8
.phx:
    rol ebx, 4
    mov edx, ebx
    and edx, 0x0F
    cmp dl, 10
    jb .phx_d
    add dl, 'A' - 10 - '0'
.phx_d:
    add dl, '0'
    mov al, dl
    call ser_putc
    loop .phx
    pop si
    pop ebx
    pop edx
    pop ecx
    pop eax
    ret

putdec:                         ; eax -> 十进制（无前导零）
    push eax
    push ecx
    push edx
    push bx
    push si
    mov bx, 0x60F              ; 数字缓冲 0x600-0x60F（倒序填充）
    mov byte [bx], 0
    mov ecx, 10
.pd_div:
    xor edx, edx
    div ecx                    ; edx:eax / ecx -> eax 商, edx 余
    add dl, '0'
    dec bx
    mov [bx], dl
    test eax, eax
    jnz .pd_div
    mov si, bx
.pd_pr:
    mov al, [si]
    test al, al
    jz .pd_done
    call ser_putc
    inc si
    jmp .pd_pr
.pd_done:
    pop si
    pop bx
    pop edx
    pop ecx
    pop eax
    ret

; ================= stage1 字符串 =================
;
; 硬约束：sector0 偏移 446-509 是 MBR 分区表（superdisk.img 需要），
; 本区所有字符串必须在偏移 446 之前结束——下方 %if 断言强制。
; msg_ld2_ok 定义在 stage2 字符串区（打印时 stage2 已加载，物理地址有效）。
msg_s1_ok:   db "[s1] COM1 ok", 13, 10, 0
msg_drive:   db "[s1] DL=", 0
msg_ld2:     db "[s1] CHS LBA1-3", 13, 10, 0
msg_fail:    db "[boot] FAILED", 13, 10, 0
msg_nl:
msg_crlf:    db 13, 10, 0
msg_hexpfx:  db "0x", 0

%if ($ - $$) > 446
%error "stage1 data crosses MBR partition-table area (446-509)"
%endif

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
    xor ax, ax
    mov ds, ax
    mov es, ax
    mov si, msg_s2
    call puts

    ; A20：先试 fast gate（port 0x92），验证失败回退键盘控制器
    ; （0x64/0x60 读写输出口 bit1）。此时尚未访问 >1MB，CHS/E820/EDD
    ; 都用 <1MB 缓冲，A20 必须在内核拷贝到 0x100000 前完成。
    in al, 0x92
    or al, 0x02
    and al, 0xFE
    out 0x92, al
    call check_a20
    jc .a20_on
    call a20_kbc
    call check_a20
    jc .a20_on
    mov si, msg_a20_bad
    call puts
    jmp fail
.a20_on:
    mov si, msg_a20
    call puts

    ; E820：BIOS 中断 15h EAX=0xE820 收集物理内存图
    mov di, 0x9000
    xor ebx, ebx
    xor bp, bp
.e820:
    ; BIOS may change segment registers. Restore ES before each E820
    ; buffer write, then restore both again before using stage2 strings.
    xor ax, ax
    mov ds, ax
    mov es, ax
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
    xor ax, ax
    mov ds, ax
    mov es, ax
    mov si, msg_e820
    call puts
    movzx eax, bp
    call putdec
    mov si, msg_nl
    call puts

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
    mov si, msg_mb
    call puts
    movzx eax, bp
    call putdec
    mov si, msg_mb2
    call puts

    ; EDD 支持检查：int13 AH=41h BX=0x55AA → BX=0xAA55
    mov si, msg_edd
    call puts
    mov ah, 0x41
    mov bx, 0x55AA
    xor dx, dx
    mov dl, [0x510]
    int 0x13
    jc edd_fail
    xor ax, ax
    mov ds, ax
    mov es, ax
    cmp bx, 0xAA55
    jne edd_fail
    mov si, msg_edd_ok
    call puts
    jmp edd_ok
edd_fail:
    xor ax, ax
    mov ds, ax
    mov es, ax
    mov si, msg_edd_bad
    call puts
    jmp fail
edd_ok:

    ; DAP @0x500：size=16, count 在 [0x502], off:seg=[0x504]:[0x506], LBA=[0x508]
    mov word [0x500], 16
    mov byte [0x501], 0
    mov word [0x504], 0
    mov word [0x506], 0x1000    ; 0x1000:0 = 线性 0x10000（bounce）
    mov dword [0x50C], 0        ; LBA 高 32 位

    ; kernel 大小：镜像尾 4 字节（文件 offset 2044 → 物理 0x83FC）
    mov eax, [0x83FC]
    test eax, eax
    jz .ksize_zero
    mov si, msg_ksize
    call puts
    call putdec                  ; eax = 字节数
    mov si, msg_ksize2
    call puts
    add eax, 511
    shr eax, 9                  ; 字节数 → 扇区数（向上取整）
    mov ebx, eax                ; 剩余扇区
    cmp ebx, 14336              ; 上限 = SUPERDISK 分区前的 raw 区 (LBA2048-16383, ~7 MiB)
    ja .ksize_big
    mov eax, ebx
    call putdec
    mov si, msg_ksize3
    call puts
    ; Preload GDTR once: pm_copy enters protected mode for every
    ; bounce->target chunk copy (real-mode segments cannot address
    ; above ~0x10FFEF and a 64 KiB limit would #GP -> triple fault).
    lgdt [gdt_desc]
    mov edi, 0x100000           ; 目标物理地址（edi 跨块持续前进）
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
    jc .read_fail
    add [0x508], ecx            ; DAP LBA += 本次扇区数（64 位）
    adc dword [0x50C], 0
    sub ebx, ecx                ; 剩余扇区 -= 本块（先减，ecx 随后改写）
    ; Fix: bounce 0x10000 -> edi 的拷贝移入保护模式（pm_copy）：
    ; 实模式段上限 64 KiB，32 位偏移必触发段界限异常。
    mov esi, 0x10000
    shl ecx, 7                  ; 扇区数 -> dword 数（*128）
    call pm_copy                ; 返回时 edi 已前进 bytes 字节
    jmp .read_loop

.read_fail:
    mov si, msg_rd_bad
    call puts
    mov eax, [0x508]
    call puthex
    mov si, msg_nl
    call puts
    jmp fail

.ksize_zero:
    mov si, msg_k0
    call puts
    jmp fail
.ksize_big:
    mov si, msg_kbig
    call puts
    jmp fail

.loaded:
    mov si, msg_loaded
    call puts

    ; 保护模式
    mov si, msg_pm
    call puts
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

; ===== pm_copy：实模式 -> PM 拷贝 -> 实模式 =====
; 输入：esi = 源（bounce 0x10000），edi = 目标物理地址，
;       ecx = dword 数（扇区数*128）。返回时 edi 已前进 ecx*4 字节。
; 只允许破坏 eax/ecx/edx/esi/edi 与标志位；ebx（读盘循环计数）保留。
; Fix: 实模式段上限 64 KiB，edi>0xFFFF 的 32 位寻址必然 #GP ->
; double fault -> triple fault；拷贝必须在保护模式下进行。
pm_copy:
    mov eax, cr0
    or eax, 1
    mov cr0, eax
    jmp 0x08:pm_copy_go       ; 远跳进入 32 位代码段

BITS 32
pm_copy_go:
    mov eax, 0x10
    mov ds, eax
    mov es, eax
    cld
    rep movsd                  ; ds:esi -> es:edi，拷贝 ecx 个 dword
    ; 标准 PM->RM 切换：先 far jump 到 16 位代码段（仍在 PM），
    ; 再清 PE，最后 far jump 回实模式标签重载 CS。
    jmp 0x18:pm_copy_back

BITS 16
pm_copy_back:                 ; 在 PM 中以 16 位代码段执行
    mov eax, cr0
    and eax, 0xFFFFFFFE
    mov cr0, eax               ; PE=0：回到实模式
    jmp 0x0000:pm_copy_ret     ; far jump：CS=0 -> base 0，IP=标签

pm_copy_ret:
    ; Fix: PM 中 ds/es 被加载为 0x10 平坦描述符；回到实模式后若不
    ; 重载，这些选择子的隐藏缓存仍是 4 GiB 平坦模型——而 edd_read
    ; 的 push/pop 会以实模式语义（base=sel*16=0x100）重建缓存，
    ; 导致 DS:0x508 等访问落到 0x608 错误物理地址。显式清零。
    xor ax, ax
    mov ds, ax
    mov es, ax
    ret

fail:
    mov si, msg_fail
    call puts
    cli
.hang32:
    hlt
    jmp .hang32

; ================= A20 例程（stage2 使用）=================
;
; check_a20：哨兵回绕测试——[0] 写 0xAA，0xFFFF:0x0010（线性 0x100000）
; 写 0x5A。A20 关时 1MB 别名到 0，[0] 变 0x5A；A20 开则 [0] 保持 0xAA。
; 两个测试位置的原始字节先保存、判定后无条件恢复（A20 关时二者别名，
; cl 与 bl 同值，恢复顺序无关）。返回 CF=1 表示 A20 已开启；返回时
; DS=0，bl/cl/dh 被破坏（调用方不得依赖）。
check_a20:
    xor ax, ax
    mov ds, ax
    mov bl, [0x0000]            ; 原始 IVT 首字节
    mov ax, 0xFFFF
    mov ds, ax
    mov si, 0x0010
    mov cl, [si]                ; 原始 0x100000 字节（A20 关时=bl 同值）
    xor ax, ax
    mov ds, ax
    mov byte [0x0000], 0xAA
    mov ax, 0xFFFF
    mov ds, ax
    mov si, 0x0010
    mov byte [si], 0x5A
    xor ax, ax
    mov ds, ax
    cmp byte [0x0000], 0x5A
    jne .on
    xor dh, dh                  ; dh=0 → A20 关
    jmp .restore
.on:
    mov dh, 1                   ; dh=1 → A20 开
.restore:
    mov [0x0000], bl            ; 恢复 IVT 首字节（ds=0）
    mov ax, 0xFFFF
    mov ds, ax
    mov si, 0x0010
    mov [si], cl                ; 恢复 0x100000；A20 关时为别名写同值
    xor ax, ax
    mov ds, ax
    test dh, dh
    jz .no
    stc
    ret
.no:
    clc
    ret

; a20_kbc：键盘控制器回退。0x64=状态/命令口（bit0 OBF、bit1 IBF），
; 0x60=数据口。流程：等 IBF 清→发 0xD0 读输出口→等 OBF 置→读值|bit1
; →等 IBF 清→发 0xD1 写输出口→等 IBF 清→写回新值。
; 新值暂存 ah：后续 in/test 只动 al，ah 不受影响。任一步超时直接
; ret，由随后的 check_a20 判定成败。
a20_kbc:
    mov cx, 0xFFFF
.k1:                            ; 等 IBF(bit1) 清零
    in al, 0x64
    test al, 0x02
    jz .k1d
    loop .k1
    ret
.k1d:
    mov al, 0xD0                ; 读控制器输出端口
    out 0x64, al
    mov cx, 0xFFFF
.k2:                            ; 等 OBF(bit0) 置位
    in al, 0x64
    test al, 0x01
    jnz .k2d
    loop .k2
    ret
.k2d:
    in al, 0x60                 ; 当前输出端口值
    or al, 0x02                 ; A20 = bit1
    mov ah, al                  ; 暂存待写回值
    mov cx, 0xFFFF
.k3:                            ; 等 IBF 清零
    in al, 0x64
    test al, 0x02
    jz .k3d
    loop .k3
    ret
.k3d:
    mov al, 0xD1                ; 写控制器输出端口
    out 0x64, al
    mov cx, 0xFFFF
.k4:                            ; 等 IBF 清零
    in al, 0x64
    test al, 0x02
    jz .k4d
    loop .k4
    ret
.k4d:
    mov al, ah
    out 0x60, al
    ret

BITS 32
pm_entry:
    mov ax, 0x10
    mov ds, ax
    mov es, ax
    mov fs, ax
    mov gs, ax
    mov ss, ax
    mov esp, 0x90000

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
gdt_code16:
    dw 0xFFFF, 0x0000
    db 0x00, 0x9A, 0x8F, 0x00   ; 16 位代码段（D/B=0），供 PM->RM 切换
gdt_end:
gdt_desc:
    dw gdt_end - gdt_start - 1
    dd gdt_start

; ================= stage2 字符串 =================
; （msg_nl / msg_fail / msg_crlf / msg_hexpfx 定义在 stage1 扇区，共用；
;   msg_ld2_ok 也在此——stage1 在 stage2 加载完成后才打印它）
msg_s2:      db "[s2] stage2 start", 13, 10, 0
msg_ld2_ok:  db "[s1] stage2 ok", 13, 10, 0
msg_a20:     db "[s2] A20 on", 13, 10, 0
msg_a20_bad: db "[s2] A20 off", 13, 10, 0
msg_e820:    db "[s2] E820 memory regions: ", 0
msg_mb:      db "[s2] mmap entries: ", 0
msg_mb2:     db " info@0xA000 mmap@0x9800", 13, 10, 0
msg_edd:     db "[s2] EDD int13 AH=41h ... ", 0
msg_edd_ok:  db "ok", 13, 10, 0
msg_edd_bad: db "FAILED", 13, 10, 0
msg_ksize:   db "[s2] kernel bytes: ", 0
msg_ksize2:  db " -> sectors: ", 0
msg_ksize3:  db " (phys 0x100000)", 13, 10, 0
msg_rd_bad:  db "[s2] int13 AH=42h failed at LBA=", 0
msg_k0:      db "[s2] kernel_size=0 (boot.img not patched?)", 13, 10, 0
msg_kbig:    db "[s2] kernel_size exceeds raw region (~7 MiB)", 13, 10, 0
msg_loaded:  db "[s2] kernel loaded -> 0x100000", 13, 10, 0
msg_pm:      db "[s2] entering PM: eax=0x2BADB002 ebx=0xA000 jmp 0x101000", 13, 10, 0

times 2044-($ - $$) db 0
dd 0                        ; kernel_size 占位，Makefile 生成镜像时写入
