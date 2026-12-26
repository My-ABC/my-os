# 11 — Build and Test

English | [中文](../zh/11-build-and-test.md)

## Build

`Makefile` auto-collects sources:

- `C_SRCS` auto-collects `src/**/*.c` **except** `src/shell/shell_ring3.c`
  (built separately into `shell3.elf`); `ASM_SRCS` covers `boot/*.asm`
  **except** `boot/gdt.asm`/`boot/paging.asm`, which are assembled with
  special flags into `gdt_asm.o`/`paging_asm.o`.
- `INCLUDE_DIRS` lists every `include/` subdirectory; keep it in sync
  when adding a new header directory (e.g. `include/shell/`).
- Link: `ld -m elf_i386 -T linker.ld -nostdlib` → `myos.bin`
  (entry `start`, kernel VMA `0xC0000000`, physical load 1 MiB).
- `make iso` wraps `myos.bin` into `myos.iso` via GRUB (`grub-mkrescue`).
- `make disk` builds `shell3.elf` (via `libmyc` + `shell3` targets) and
  populates `disk.img` with the standard layout via
  `add_disk_layout` in `test/integration/fat32_image.py`:
  `/boot/kernel` (the `myos.raw` image, archival only — booting goes
  through the GRUB ISO or `-kernel` paths, not this file),
  `/boot/shell3.elf`,
  and `/home/{tetris,snake,guess}.elf`, built by the `examples`
  target (`make examples`, also a `disk` dependency) from
  `mini-libc/examples/`. An existing image is updated in place and
  stale root-level copies of the same basenames are removed; files
  added by other means are preserved. `make run` depends on
  `iso disk` and attaches the image unconditionally, so the supervisor
  auto-starts the Ring 3 shells. Other run targets: `run-kernel`,
  `run-nographic`, `run-serial`, `run-disk`, `run-q35`, `run-q35-nographic`.
- `make test-libmyc` runs the mini-libc QEMU suite.

Common flags: `-m32 -ffreestanding -fno-pie -fno-stack-protector -O2 -g`
plus `-MMD -MP` dependency tracking. Optional defines: `PANIC_DEMO`,
`ELF_DEMO`, `KEYBOARD_DEMO`, `SCANCODE_SET=n`,
`PMM_QEMU_HIGHMEM_TEST`.

## Host tests (`make test`)

- `test/python/` — unittest-discovered contract tests that read kernel
  sources and assert structural invariants (architecture, memory, ELF,
  storage/shell). `test_storage_shell_contracts.py` concatenates the
  split FAT32 sources in dependency order before matching function
  bodies.
- `test/c/` + `test/shell/` — host-compiled C suites launched by shell
  scripts via `test/support/compile_c_test`.

## QEMU integration (`make test-qemu`)

`test/integration/run_qemu_integration.py` boots `myos.bin` under
`qemu-system-i386` (128 MiB) with a generated FAT32 test disk
(`fat32_image.py` via `mkfs.fat`), drives the shell through the QEMU
monitor `sendkey`, and reads output over **two** serial TCP sockets —
COM1 kernel diagnostics and COM3 Ring 3 `IO_WRITE` mirror
(`qemu_session.py`, COM2 is `-serial none`). Scenario modules:
`shell_scenarios.py` (boot, storage, `cp`/`mv`/`cp -r`, LFN case),
`ring3_scenarios.py`, `page_fault_scenarios.py`
(`stack.elf`/`faultu.elf`/`faultp.elf`/`oom.elf`/`kfault.elf` from
`fault_demo.asm`). A passing run ends with `PASS: QEMU integration
suite` and `ALL PASS`; `DEFAULT_TIMEOUT` is 150 s. Two QEMU sessions
are used: the main suite ends with the user-heap OOM kill (heap blocks
leak on process death, so no later check may need fresh pages), and a
dedicated second session verifies that a kernel-mode page fault panics
(`kfault.elf` passes a bad pointer to `MEMORY_REALLOC`, which still
dereferences it unchecked), since the panic reboots the machine.

## High-memory test (`make test-qemu-highmem`)

Separate bounded run with 6 GiB guest RAM exercising
`pmm_alloc_page_at_or_above(4 GiB)` and PAE mapping/verification. Only
run on hosts with enough memory.

## Running on tiny386 (`~/tiny386`)

The [My-ABC/tiny386](https://github.com/My-ABC/tiny386) fork provides
the hardware emulation MyOS needs: a CR4 register with a 3-level PAE
page walk (incl. large pages), the CPUID PAE bit, a stale-PIC-IRQ
guard, and 0xff reads for absent UARTs.

```bash
cd ~/my-os && make build && make superdisk
cp build/superdisk.img ~/tiny386/superdisk.img
cd ~/tiny386 && make USE_SLIRP=n USE_TUNTAP=n USE_FAST=y
./tiny386 tiny386.ini        # X11 window + keyboard input
./tiny386_headless tiny386.ini  # serial log only, no window
```

Key `tiny386.ini` settings: `[cpu] gen = 6` (gen<=4 lacks the ID flag
in EFLAGS_MASK, hanging the kernel's CPUID precheck), `bios`/
`vga_bios` under `roms/`, `hda = superdisk.img` (paths are relative
to the launch directory). Known limits: 32-bit physical addressing
(<=4 GiB RAM), no COM2/3/4 UARTs (writes dropped, reads 0xff — the
Ring-3 COM3 mirror never stalls), ATA over PIO.
