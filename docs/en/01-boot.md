# 01 — Boot

English | [中文](../zh/01-boot.md)

## Multiboot header

`boot/boot.asm` starts with a Multiboot header (`0x1BADB002`, flags `0x07`)
so GRUB loads the kernel at physical 1 MiB and jumps to `start` with
`%ebx` = physical address of the Multiboot information structure. The
header also requests a 640x480 video mode.

## Early page tables

Before any C code runs, `boot.asm`:

1. Verifies CPUID PAE support (CPUID leaf 1, EDX bit 6); hangs if absent.
2. Builds static PAE page tables in `.bss`:
   - `early_pae_pdpt` + `early_pae_pd0..pd3` — four 512-entry page
     directories.
   - `early_pae_pt_low` — 16 MiB low identity map (PAE page-directory
     entries map 2 MiB each via `PAE_PAGE_SIZE`; the fill loop actually
     populates page-table entries covering the first 16 MiB).
   - `early_pae_pt_high` — high-half alias: virtual `0xC0000000` maps to
     physical `0x00100000` (kernel load address) for 16 MiB.
3. Sets CR4.PAE (bit 5), loads CR3 with `early_pae_pdpt`, sets CR0.PG
   (bit 31).

This early layout exists only to reach `kmain`; `paging_init()` later
replaces it with the runtime page tables (see [02-memory.md](02-memory.md)).

## Entering kmain

After paging is enabled, `boot.asm` jumps to `.pae_entry`, restores `%ebx`
(the Multiboot info pointer saved on the stack), and calls `kmain`.
Failure paths (`PAE unsupported`, post-`kmain` return) enter `cli; hlt`
loops.

## kmain init sequence

`src/kernel.c:kmain(uint32_t multiboot_info)` performs, in order:

1. `gdt_init()` + `tss_init()` — descriptor tables.
2. `serial_init()` — early debug output on COM1.
3. `pmm_init(multiboot_info)` — bitmap allocator seeded from the Multiboot
   memory map.
4. `paging_init()` + `tss_update_cr3()` — runtime PAE tables; TSS `esp0`
   follows the new CR3.
5. Optional `highmem_qemu_test()` under `PMM_QEMU_HIGHMEM_TEST`.
6. Remaps the Multiboot info page(s) into the low identity map so VBE
   probing can read them later.
7. `vbe_initialize(multiboot_info)` (BIOS VBE info captured pre-boot),
   then `vga_init()`, then `vt_init()` (per-terminal screen backing
   stores — see [15-virtual-terminals.md](15-virtual-terminals.md)).
8. `ata_init()` probe; on success `cmd_disk(1, 0)` mounts FAT32.
9. `idt_init()` — exception/IRQ/syscall gates.
10. Heap self-tests (`kmalloc`/`kfree`/`kcalloc`/`krealloc`) and a
    PMM+mapping smoke test at `0x00800000`.
11. `pic_remap()` (masks IRQ2, keeps IRQ0/1 masked), `pit_init(100 Hz)`,
    `keyboard_init()`, `sti`, `tsc_init()`, `rtc_init()`.
12. Boot-time VGA/serial banner output and RTC time display.
13. Demo paths under `PANIC_DEMO` / `ELF_DEMO` / `KEYBOARD_DEMO`;
    otherwise `shell3_supervisor()` — which auto-starts `/boot/shell3.elf`
    on both virtual terminals when the disk image provides it, falls
    back to the kernel `start_shell()` when no disk is mounted, the
    file is missing, or vt 0's shell3 spawn permanently fails (5
    transient retries then ELF errors latch `spawn_failed`), and keeps
    respawning dead shells via `vt_service()`.
    See [07-shell.md](07-shell.md) and
    [15-virtual-terminals.md](15-virtual-terminals.md).

> Note: `kmain` mixes real init with boot-time self-test logging. The
> serial markers (`MyOS v0.0.1`, `[HEAP] ...`, `[PAGING] ...`) are part of
> the QEMU integration contract in `test/integration/`.

## Disk boot path (`boot/bootloader.asm`)

`make boot-img` builds `build/boot.img`, a raw hard-disk image booted
with `qemu-system-i386 -drive file=build/boot.img,format=raw,if=ide`:

- Sector 0: stage-1 MBR (serial init, CHS read of
  sectors 1–3 to `0x7E00`). The BIOS drive letter in `DL` is saved to
  `0x510` — int13 calls never hardcode a drive number.
- Sectors 1–3: stage-2 — A20 enable (fast gate port `0x92`, verified by
  a wrap-around sentinel test; falls back to the keyboard controller
  ports `0x64`/`0x60` if verification fails), E820 memory map converted
  to Multiboot mmap
  format at `0x9800`, Multiboot info at `0xA000` (flags `0x41`), EDD
  check (`AH=41h`), then the kernel is read from **LBA 2048**.
- File offset 2044 (phys `0x83FC`): kernel size in bytes, patched by
  the Makefile.
- LBA 2048+: kernel raw binary (`objcopy -O binary`), loaded to
  `0x100000`.

BIOS int13/int15 calls may change `DS/ES`; the bootloader explicitly
restores them to zero after BIOS calls and before accessing stage-2 buffers
or serial strings, and resets the `ES:DI` buffer segment before each E820
call.

int13 EDD's DAP uses a 16:16 `seg:off` buffer, capping linear addresses
at ~`0x10FFEF`, so the kernel cannot be read directly to `0x100000`.
Stage-2 reads ≤127-sector chunks into a bounce buffer at `0x10000` and
copies each chunk up with `rep movsd` inside a brief protected-mode
excursion (`pm_copy`): real-mode segments are limited to 64 KiB, so a
32-bit `rep movsb` in real mode would fault on the segment limit. Serial
output is verbose: `[s1]` stage-1 lines (COM1, drive
letter, stage-2 CHS read), `[s2]` stage-2 lines (A20, E820 region
count, mmap entries, EDD check, kernel byte/sector counts,
load/PM handoff). Failures print a
descriptive `[s1]`/`[s2]`/`[boot] FAILED` line and halt. The handoff contract is `eax=0x2BADB002`,
`ebx=0xA000` (Multiboot info), then `jmp 0x101000` (`start`).

> Floppy boot is not viable: SeaBIOS's floppy int13 has no EDD
> (`AH=41h/42h` fail), and QEMU floppy images max out at 2.88 MiB while
> the kernel raw binary is >5 MiB. The bootloader therefore targets the
> hard-disk MBR path only.

## Single-disk image (`make superdisk`)

`make superdisk` builds `build/superdisk.img`, one raw image combining
boot code, kernel, and filesystem — booted the same way as `boot.img`:

- Sector 0: same MBR bootloader, plus a partition-table entry patched in
  at file offset 446. Stage-1 code/strings must therefore end before
  offset 446 — an `%if` assert in `bootloader.asm` enforces this.
- LBA 2048: kernel raw binary (unchanged contract).
- LBA 16384: a FAT32 partition whose contents are exactly `disk.img`
  (`type 0x0C`, size = disk sectors). The kernel's `fat32_init` partition
  scan finds it and mounts `/boot` + `/home` as usual.

`make run-superdisk` boots it. Kernel raw occupies LBA 2048–16383
(~7 MiB budget); if the kernel outgrows that, raise
`SUPERDISK_PART_LBA` in the Makefile.
