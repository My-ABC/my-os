# 01 — 启动流程

[English](../en/01-boot.md) | 中文

## Multiboot 头

`boot/boot.asm` 开头是 Multiboot 头（magic `0x1BADB002`，flags `0x07`），
GRUB 据此把内核加载到物理 1 MiB 并跳转到 `start`，`%ebx` 为 Multiboot
信息结构的物理地址。头部同时请求 640x480 视频模式。

## 早期页表

任何 C 代码运行之前，`boot.asm`：

1. 检查 CPUID PAE 支持（CPUID leaf 1，EDX bit 6），不支持则挂起。
2. 在 `.bss` 中构建静态 PAE 页表：
   - `early_pae_pdpt` + `early_pae_pd0..pd3` —— 四个 512 项页目录。
   - `early_pae_pt_low` —— 前 16 MiB 低端恒等映射。
   - `early_pae_pt_high` —— 高半区别名：虚拟 `0xC0000000` 映射到物理
     `0x00100000`（内核加载地址），共 16 MiB。
3. 置位 CR4.PAE（bit 5），CR3 载入 `early_pae_pdpt`，置位 CR0.PG
   （bit 31）。

这套早期布局只为到达 `kmain`；运行时页表由 `paging_init()` 重建（见
[02-memory.md](02-memory.md)）。

## 进入 kmain

分页启用后，`boot.asm` 跳到 `.pae_entry`，从栈上恢复 `%ebx`
（Multiboot 信息指针）并调用 `kmain`。失败路径（PAE 不支持、`kmain`
返回后）进入 `cli; hlt` 循环。

## kmain 初始化序列

`src/kernel.c:kmain(uint32_t multiboot_info)` 按顺序执行：

1. `gdt_init()` + `tss_init()` —— 描述符表。
2. `serial_init()` —— COM1 早期调试输出。
3. `pmm_init(multiboot_info)` —— 依据 Multiboot 内存图建立位图分配器。
4. `paging_init()` + `tss_update_cr3()` —— 运行时 PAE 页表；TSS 的
   `esp0` 跟随新的 CR3。
5. `PMM_QEMU_HIGHMEM_TEST` 宏下可选的 `highmem_qemu_test()`。
6. 把 Multiboot 信息页重映射进低端恒等映射，供后续 VBE 探测读取。
7. `vbe_initialize(multiboot_info)`（BIOS VBE 信息在启动前捕获），
   然后 `vga_init()`，再 `vt_init()`（每终端屏幕备份，见
   [15-virtual-terminals.md](15-virtual-terminals.md)）。
8. `ata_init()` 探测；成功则 `cmd_disk(1, 0)` 挂载 FAT32。
9. `idt_init()` —— 异常/IRQ/系统调用门。
10. 堆自检（`kmalloc`/`kfree`/`kcalloc`/`krealloc`）与 `0x00800000`
    处的 PMM+映射冒烟测试。
11. `pic_remap()`（屏蔽 IRQ2，IRQ0/1 保持屏蔽）、`pit_init(100 Hz)`、
    `keyboard_init()`、`sti`、`tsc_init()`、`rtc_init()`。
12. 启动期 VGA/串口 banner 与 RTC 时间显示。
13. `PANIC_DEMO` / `ELF_DEMO` / `KEYBOARD_DEMO` 宏控制的演示路径；
    否则进入 `shell3_supervisor()`——磁盘镜像提供 `/boot/shell3.elf` 时在
    两个虚拟终端上自动启动，未挂载磁盘、文件缺失，或 vt 0 的
    shell3 拉起永久失败（5 次瞬时重试后 ELF 错误锁存
    `spawn_failed`）时回退内核 `start_shell()`，并通过
    `vt_service()` 自动重启死亡的 shell。
    见 [07-shell.md](07-shell.md) 与
    [15-virtual-terminals.md](15-virtual-terminals.md)。

> 注意：`kmain` 把真实初始化和启动期自检日志混在一起。串口标记
> （`MyOS v0.0.1`、`[HEAP] ...`、`[PAGING] ...`）是
> `test/integration/` QEMU 契约的一部分。

## 硬盘引导路径（`boot/bootloader.asm`）

`make boot-img` 生成 `build/boot.img` 原始硬盘镜像，用
`qemu-system-i386 -drive file=build/boot.img,format=raw,if=ide` 引导：

- 扇区 0：stage-1 MBR（串口初始化、CHS 读扇区 1–3
  到 `0x7E00`）。BIOS 给的盘号 `DL` 存入 `0x510`，int13 一律不硬编码。
- 扇区 1–3：stage-2——先开 A20（fast gate `0x92`，哨兵回绕测试验证，
  失败回退键盘控制器 `0x64`/`0x60`），再做 E820 内存图转 Multiboot
  mmap 格式放 `0x9800`，
  Multiboot info 放 `0xA000`（flags `0x41`），EDD 检查（`AH=41h`），
  然后从 **LBA 2048** 读内核。
- 文件偏移 2044（物理 `0x83FC`）：内核字节数，由 Makefile patch。
- LBA 2048+：内核 raw binary（`objcopy -O binary`），加载到 `0x100000`。

BIOS 的 int13/int15 调用可能改变 `DS/ES`；bootloader 在中断返回后、
再次访问 stage2 缓冲区或串口字符串前会显式恢复它们为 0，并在每次
E820 调用前重设 `ES:DI` 缓冲区段。

int13 EDD 的 DAP 缓冲区是 16:16 `seg:off`，线性地址上限约
`0x10FFEF`，无法直接读到 `0x100000`。stage-2 每次读 ≤127 扇区到
`0x10000` 的 bounce buffer，再由 `pm_copy` 短暂进入保护模式用
`rep movsd` 拷到高位（实模式段上限 64 KiB，实模式下 32 位
`rep movsb` 会触发段界限异常）。串口输出为详细文本：`[s1]`
stage-1 各行（COM1、盘号、
stage-2 CHS 读取），`[s2]` stage-2 各行（A20、E820 区域数、mmap 项数、
EDD 检查、内核字节/扇区数、
加载与保护模式交接）。失败时打印描述性 `[s1]`/`[s2]`/`[boot] FAILED`
后挂起。交接约定
`eax=0x2BADB002`、`ebx=0xA000`（Multiboot info），随后
`jmp 0x101000`（`start`）。

> 软盘引导不可行：SeaBIOS 软盘 int13 无 EDD（`AH=41h/42h` 失败），
> 且 QEMU 软盘镜像上限 2.88 MiB，小于 >5 MiB 的内核 raw。
> bootloader 只支持硬盘 MBR 路径。

## 单盘镜像（`make superdisk`）

`make superdisk` 生成 `build/superdisk.img`，把引导代码、内核和
文件系统合进同一块盘，引导方式与 `boot.img` 相同：

- 扇区 0：同一个 MBR bootloader，文件偏移 446 处 patch 进一个分区表
  项。stage-1 代码/字符串因此必须在偏移 446 之前结束——
  `bootloader.asm` 里的 `%if` 断言强制。
- LBA 2048：内核 raw binary（约定不变）。
- LBA 16384：FAT32 分区，内容即 `disk.img`（`type 0x0C`，大小 =
  disk 扇区数）。内核 `fat32_init` 的分区扫描找到它，照常挂载
  `/boot` + `/home`。

`make run-superdisk` 直接引导。内核 raw 占 LBA 2048–16383
（约 7 MiB 上限）；超出时调大 Makefile 里的 `SUPERDISK_PART_LBA`。
