# MyOS Project TODO

This document tracks completed work and the project roadmap. When an item is completed, update both this file and [TODO-zh.md](./TODO-zh.md), and keep the English and Chinese READMEs and the kernel agent guide in sync.

## Completed

### Kernel, Memory, and Program Execution

- [x] Established the 32-bit x86 Multiboot/GRUB boot flow, including GDT, IDT, TSS, and basic interrupt handling.
- [x] Implemented kernel paging, PAE page tables, and high-memory mapping. The PMM supports physical addresses below 64 GiB, has host tests for page allocation above 4 GiB, and the optional QEMU `-m 6G` test allocates a real page at `0x100000000`, maps it, verifies writes and reads, then frees and reallocates it.
- [x] Implemented the kernel heap allocator and a basic user heap allocation interface.
- [x] Implemented basic Ring 3 process scheduling and process-management commands; up to four concurrent user processes (`RING3_PROCESS_COUNT`).
- [x] Added the basic `IO_WRITE` and `PROC_GETPID` system calls.
- [x] Implemented ELF32 loadable-segment validation/loading and BSS zeroing, plus built-in and disk-based ELF program execution.
- [x] Fixed a possible infinite reboot after PAE changes on the GRUB ISO boot path; build rules now track header dependencies to avoid reusing stale objects after ABI changes.
- [x] Reorganized the syscall ABI into two-level class/sub-operation numbering: `eax` selects one of seven classes (`SYS_IO`/`SYS_TIME`/`SYS_MEMORY`/`SYS_POWER`/`SYS_PROCESS`/`SYS_FS`/`SYS_SIG`), `ebx` the sub-operation, and arguments moved to `ecx`/`edx`/`esi`; added `TIME_TO` for UTC±offset conversion and updated the sigreturn trampoline, all asm demos, contract tests, and bilingual ABI docs.

### ATA, FAT32, and Shell

- [x] Implemented ATA primary-master PIO/LBA28 sector access and startup device detection; the Shell omits the disk-path prompt when no disk is detected.
- [x] Implemented FAT32 mounting and file/directory operations, with automatic mount attempts when an ATA disk is detected.
- [x] Implemented FAT32 ASCII long file names (LFN) and 8.3 aliases, including names such as `help_aaaaa.1234`, with LFN sequence and checksum validation.
- [x] Implemented the `utf16LE_to_ascii` and `ascii_to_utf16LE` conversion interfaces.
- [x] Implemented the Shell's current-path prompt and navigation through existing directories, including `cd ..`; `cd` does not create directories, and `ls` defaults to the current directory while accepting an optional path.
- [x] Implemented `rmdir -f` to recursively remove non-empty directories while protecting the current directory and its parents.
- [x] Implemented `cp`/`cp -r`/`mv` file and directory operations with Linux-style destination semantics.
- [x] Implemented the `run` command to load and execute an ELF32 program from a FAT32 disk.
- [x] Added filesystem syscalls `FS_OPEN`/`CLOSE`/`READ`/`WRITE`/`UNLINK`/`MKDIR`/`RMDIR`/`STAT`/`GETCWD`/`CHDIR`/`RENAME`/`READDIR` (`SYS_FS` ops 1–12), `PROC_EXIT`/`PROC_YIELD`/`PROC_LIST`/`PROC_SET_FG`/`PROC_EXEC` (`SYS_PROCESS`), `TIME_GET` (`SYS_TIME`), and signal syscalls `SIG_KILL`/`SIG_SIGNAL`/`SIG_RETURN` (`SYS_SIG`); user pointers are validated by page presence (`sys_user_buffer_ok`) and paths resolve through the shared `fat32_resolve_path`/`g_cwd`.
- [x] Implemented signal delivery end to end: `SIGINT`/`SIGKILL` only, per-process pending/blocked/handler state, Ctrl+C `KEYBOARD_KEY_SIGINT` → foreground `SIGINT`, fatal-default termination, and user handler invocation via a per-process restorer trampoline at `0x00900000` plus `SIG_RETURN` context restore.
- [x] Implemented shell line editing: 16-entry history (Up/Down), cursor movement (Left/Right), insertion and Backspace editing with full-line repaint, double-quoted arguments, `\n`/`\\`/`\"` escapes with unknown-escape warnings, Ctrl+C `^C` echo + line discard + prompt redraw, and differentiated ELF/`run` error messages (bad image vs. process slots full vs. read failure).
- [x] Made `echo` write to both the screen and COM1 serial so scripted/headless sessions keep serial visibility; removed the `secho` command.
- [x] Added a unittest-style QEMU integration framework (`QemuTestCase` with `assert*` helpers, per-method PASS lines) alongside the existing bounded session orchestration; check results are marked with `✓ PASS`/`✗ FAIL`.
- [x] Fixed RTC 12/24-hour handling: PM flag is extracted before BCD decode, decoded hours >12 fall back to 24-hour values for RTCs with unreliable mode bits, and all QEMU invocations pass `-rtc base=utc` so the guest RTC reads UTC for the UTC→Beijing conversion. `time` accepts `time 12`/`time 24`.
- [x] Guarded `vbe_put_pixel` against out-of-bounds coordinates (serial diagnostic instead of an intermittent kernel panic).
- [x] Added virtual terminals: two ttys switched with F1/F2, each running its own `shell3.elf` Ring 3 process with preserved screens; per-vt keyboard buffers and foreground-pid slots, deferred switching via `vt_service`, offscreen VBE backing stores in the `0xD0000000`–`0xE0000000` window, and automatic per-vt shell respawn. See `docs/en/15-virtual-terminals.md`.
- [x] Routed Ring 3 `IO_WRITE` output to COM3 as a single global mirror (COM1 keeps kernel-side output) and extended the QEMU harness to capture COM1 and COM3 into separate buffers.
- [x] Booted into `/boot/shell3.elf` through the `shell3_supervisor` vt spawner with auto-restart on every terminal; the kernel shell remains only as a fallback when no disk is mounted or the ELF is missing/unloadable.

### Drivers, Console, and Power

- [x] Implemented the basic platform drivers: PIC interrupt-controller setup, the PIT IRQ0 timer, PS/2 keyboard scancode decoding (including Ctrl+C `KEYBOARD_KEY_SIGINT` injection), the VGA text-mode console, VBE framebuffer initialization from GRUB multiboot info with bounded pixel drawing, COM1 serial output, and the RTC.
- [x] Implemented ACPI table discovery and FADT parsing, including S5 shutdown through the PM1a control block with graceful fallback when tables or registers are unavailable.
- [x] Hardened the syscall/UART edges after the P0–P3 audit (`AUDIT.md`): bounded serial TX waits so a missing UART cannot hang the kernel, `IO_WRITE` copies user strings through a bounded 4096-byte kernel buffer, `IO_READ` validates buffer/size, and user pointers are checked by page presence via `sys_user_buffer_ok`/`paging_mm_get_phys`.

### Project Structure, Tests, and Documentation

- [x] Organized source and header files while keeping `src/kernel.c` as the kernel entry point and grouping code under `arch/x86`, `mm`, `os`, `drivers`, `fs`, and `lib`.
- [x] Organized tests by purpose, separating Python tests, host C tests, Shell launchers, and QEMU integration tests; added the optional `make test-qemu-highmem` test for real high-page allocation and access.
- [x] Added host and QEMU integration tests covering PAE/PMM, high physical-page allocation and access, FAT32 LFN, Shell operations, Ring 3 processes, and disk ELF execution.
- [x] Created the project roadmap and documented its entry points in both READMEs and the kernel agent guide.
- [x] Created the bilingual architecture documentation series under `docs/en` and `docs/zh` (numbered chapters from boot through virtual terminals, plus driver-gap analysis and the memory-isolation chapter), with synchronized language links; chapters were re-verified against the current code during the vt-f1-f2 audit.

## Kernel, User Space, and System Calls

- [x] **Complete ISR14 page-fault handling**
  - [x] Distinguish user- and kernel-mode faults using the error code and interrupted privilege level.
  - [x] Demand-map pages only for registered ELF segments, the user heap, and the user stack.
  - [x] Distinguish unmapped pages from protection violations; terminate the process on illegal user access and panic on illegal kernel faults.
  - [x] Zero user pages before mapping and correctly release resources when allocation or mapping fails.
  - [x] Test valid demand mapping, out-of-range access, protection violations, kernel faults, and out-of-memory behavior. (QEMU covers all five via `stack.elf`/`faultu.elf`/`faultp.elf`/`oom.elf`/`kfault.elf`; the kernel-fault panic runs in a dedicated second session because it reboots the machine.)
  - Entry point: [isr14_handler](./src/arch/x86/trap.c).
- [x] **Implement high-precision timed wait**
  - [x] Calibrate the TSC against the PIT and expose a timestamp/delay helper.
  - [x] Add a `SYS_TIME`/`TIME_SLEEP` syscall taking a microsecond duration.
  - [x] Verify sub-millisecond sleep precision and signal checks with QEMU tests.
- [ ] **Complete the user-space and system-call interfaces**
  - [ ] Define a stable, versioned system-call ABI, argument conventions, and error codes. (Class/op are packed into `eax` as `(class << 8) | op` — ah/al — with args in `ecx`/`edx`/`esi` and `ebx` unused; documented in `docs/en/04-syscall-abi.md`; no versioning yet.)
  - [ ] Validate user pointers, lengths, and address ranges; provide safe user/kernel data-copy helpers. (FS and console syscalls validate pointers by page presence via `sys_user_buffer_ok`/`paging_mm_get_phys`; `MEMORY_REALLOC` still dereferences the block header unchecked and is kept as the `kfault.elf` panic demo.)
  - [ ] Complete process creation, exit, wait, signal/event, and resource-reclamation interfaces. (`PROC_EXIT`/`PROC_YIELD`/`PROC_LIST`/`PROC_SET_FG`/`PROC_EXEC` and the signal set exist; still no fork/wait or per-process fd table.)
  - [ ] Add system calls for file, directory, console, time, and device access. (`SYS_FS` ops 1–12, `TIME_GET`/`TIME_TO`/`TIME_SLEEP`, and console read/write exist; device access is still missing.)
  - [ ] Add host and QEMU tests for the ABI and invalid-argument handling. (QEMU covers happy paths and signal delivery; invalid-argument coverage is partial.)
- [ ] **Implement a signal mechanism** (only `SIGINT`/`SIGKILL` so far; more numbers, `sigprocmask`-style blocking APIs, and nested delivery remain)
  - [x] Define signal numbers, delivery semantics (poll-based at IRQ0/syscall wait points, not synchronous faults), and per-process pending/blocked signal state.
  - [x] Add system calls to send a signal to a process (`SIG_KILL`) and to register/replace a user-mode handler (`SIG_SIGNAL`); `SIG_RETURN` restores the interrupted context after a handler returns.
  - [x] Ensure delivery cannot corrupt the `irq_frame` contract or an in-flight syscall; terminate the process on unhandled fatal signals. (Delivery saves the whole frame and rebuilds it on the user stack; a delivered-into syscall frame is abandoned rather than restarted.)
  - [x] Cover delivery, blocking, and termination with QEMU tests. (`sigdemo.elf` verifies handler invocation, register restore, and continuation; Ctrl+C termination is covered by the Ring 3 scenario.)
- [x] **Implement per-process page tables for memory isolation**
  - [x] Give each Ring 3 process its own user address space (per-process CR3 on context switch) instead of sharing one page table. (Private PDPT[0]->PD per `struct user_mm`, shared kernel PDPT[3]; CR3 switches in `ring3_timer_switch`/yield/terminate.)
  - [x] Classify mappings as per-process (user heap, stacks, ELF segments) vs. shared (kernel half, low 4 MiB supervisor identity map). (Signal trampoline is per-process; `.user.text`/low identity pages are borrowed, marked with PTE bit 9.)
  - [x] Handle TLB invalidation on CR3 switches, page-fault ownership, and releasing per-process mappings on exit. (CR3 reload flushes non-global TLB entries; ISR14 demand-maps only into the current process's mm; `paging_mm_release` frees all owned user pages.)
  - [x] Verify with QEMU tests that one process cannot observe or corrupt another's memory and that kernel mappings stay inaccessible. (Full `make test-qemu` suite passes; isolation is structural via private page tables.)
- [ ] **Implement a kernel diagnostics and logging subsystem (dmesg / ring buffer)**
  - [ ] Add a fixed-size kernel log ring buffer with severity levels and timestamps.
  - [ ] Route kernel diagnostics through the log and add a `dmesg`-style shell command to dump or review it.
  - [ ] Define wraparound behavior, SMP-ready locking, and log-level filtering.
- [ ] **Complete the Shell and migrate it to Ring 3**
  - [x] Gradually move command parsing, interaction, and built-ins out of the kernel. (`src/shell/shell_ring3.c` + `include/shell/shell_ring3.h`, built as `build/shell3.elf` via `make shell3`.)
  - [x] Use system calls to access the console, filesystem, processes, and devices.
  - [ ] Provide basic command-line editing, history, error codes, and executable search. (Both shells now have line editing, 16-entry history, escapes, and differentiated errors; executable search/PATH lookup is still missing.)
  - [x] Ensure the kernel can recover control if the user Shell crashes or exits. (The vt layer respawns `shell3.elf` on every terminal via `vt_service`; transient spawn failures retry at ~1 Hz and only permanent ELF errors latch.)
- [ ] **Extend virtual-terminal support**
  - [ ] Support more than two terminals (extend the vt array, per-vt foreground slots, and F-key map together).
  - [ ] Add scrollback buffers; each vt currently keeps only one screen.
  - [ ] **Retry VGA text hardware scroll (CRTC start address)** — attempted in `796d01b`/`7e710b5` and reverted: every scroll turned the screen pure black while the system kept running (F2→F1 restored it). Boot log scrolled fine, then the display died; CRTC trace showed `start=720 sr=9` while VRAM still held the expected rows 9–33 of content, so the window should have been visible. Likely cause: QEMU applies `params.start_addr * 4` as the byte offset into video RAM (`hw/display/vga.c`), i.e. the start-address unit is probably not the character-cell index we wrote — needs verification against real VGA docs and a unit fix (or per-scanline start address). Reverted to software memmove scroll; games cursor hide/show kept. Note: after an F2→F1 recovery, running `help` in that build scrolls again and reliably re-triggers the black screen (help output always crosses a scroll boundary).
  - [ ] Split the COM3 mirror into per-vt streams and make VBE backing-store allocation failure non-fatal.
  - Entry points: [vt.c](./src/drivers/vt.c), [15-virtual-terminals.md](./docs/en/15-virtual-terminals.md).

## Inter-Process Communication

- [ ] **Implement pipes and IPC primitives**
  - [ ] Add anonymous pipes (`SYS_PIPE`) backed by bounded kernel buffers with blocking read/write semantics.
  - [ ] Support fd redirection so pipelines like `cmd1 | cmd2` work between user processes (requires per-process fd tables, which do not exist yet).
  - [ ] Extend toward named pipes or additional IPC primitives (shared memory, message queues) as needed.
- [ ] **Implement I/O redirection**
  - [ ] Provide fd duplication/redirect support (`dup2`-style) on top of per-process fd tables.
  - [ ] Support `>`, `>>`, and `<` redirection in the shell once user-side command execution exists.

## Filesystem, Storage, and Caches

- [ ] **Complete filesystem and Shell storage workflows**
  - [ ] Systematically review FAT32 path resolution, directory bounds, error propagation, and corrupt-disk handling.
  - [ ] Complete file-handle and open/close/sequential-read/write interfaces for user programs. (`SYS_FS` fd ops 1–4 and the mini-libc `fs.h`/`unistd.h` wrappers exist; the fd table is global, not per-process.)
  - [x] Add common operations such as copy, move, and rename, with persistence and regression tests. (`cp` copies files and `cp -r` copies directory trees; `mv` renames/moves files and directories with Linux semantics — existing directory destinations receive the source, existing file destinations are replaced, and directory-into-itself moves are rejected.)
  - [x] Document the supported scope and limits for LFN, short-name aliases, and non-ASCII names. (Shell-created entries always carry LFN preserving case; lookups match LFN case-sensitively and fall back to the 8.3 short name only when no LFN exists. See README.)
- [ ] **Implement a block cache**
  - [ ] Add a cache indexed by device and LBA with a replacement policy.
  - [ ] Define consistency, write-back/sync, invalidation, and error-propagation rules.
  - [ ] Use the cache in FAT32 and validate I/O performance and data consistency.
- [ ] **Implement a page cache**
  - [ ] Associate file-content pages with physical-page management, file offsets, and write-back.
  - [ ] Support cache hits, dirty-page write-back, invalidation, and block-cache coordination.
  - [ ] Reuse the page cache for executable loading and file mappings.

## Hardware, Devices, and ACPI

- [ ] **Inventory and enumerate driver-ecosystem gaps**
  - [x] Review the capabilities and limits of existing ATA, keyboard, PIC/PIT, RTC, VGA/VBE, and ACPI drivers. (See `docs/en/12-driver-gaps.md` / `docs/zh/12-driver-gaps.md`.)
  - [x] List missing drivers by bus/device category, with priorities and test devices. (Same document; includes a suggested adoption order.)
  - [ ] Select and implement drivers incrementally based on actual needs; do not promise blanket compatibility in advance.
- [ ] **Establish a device subsystem**
  - [ ] Design common device, bus, and driver registration/probing interfaces.
  - [ ] Add device-resource management, driver matching, lifecycle management, and error recovery.
  - [ ] Evaluate and implement PCI enumeration to support future network-card and other PCI drivers. (Promoted to the dedicated "Implement PCI bus enumeration" item below.)
- [ ] **Implement PCI bus enumeration**
  - [ ] Add PCI configuration-space access (mechanism 1, ports `0xCF8`/`0xCFC`) with read/write helpers.
  - [ ] Enumerate buses/devices/functions, read vendor/device IDs, and class codes; log the bus map over serial.
  - [ ] Discover and assign BARs (memory and I/O windows) without conflicting with existing ISA devices.
  - [ ] Provide basic INTx interrupt routing so PCI devices can signal the PIC/APIC.
  - [ ] Validate against QEMU `-device` fixtures (e1000, ich9-ahci, qemu-xhci, bochs-display) per `docs/en/12-driver-gaps.md`.
- [ ] **Add GPU support**
  - [ ] Enumerate display-class PCI devices and identify GPU candidates (bochs-display, virtio-gpu, VMware SVGA, QXL).
  - [ ] Extend the framebuffer abstraction to cover GPU-provided scanout surfaces.
  - [ ] Evaluate 2D/3D acceleration paths (bochs 2D, virtio-gpu, or a userspace graphics stack); keep the scope experimental.
- [ ] **Add PS/2 mouse support**
  - [ ] Implement the PS/2 auxiliary-port protocol (0x60/0x64 command bytes, IRQ12, 3-byte packet decode with sign extension).
  - [ ] Expose pointer position/buttons to Ring 3 (new syscall op or input-event queue) so shells/games can use it.
  - [ ] Validate under QEMU `-device usb-tablet`/`i8042` mouse fixtures.
- [ ] **Complete ACPI support**
  - [ ] Organize ACPI table discovery, mapping, length checks, and checksum validation into bounded common interfaces.
  - [ ] Parse MADT to provide processor and interrupt-controller information.
  - [ ] Evaluate HPET, MCFG, and related hardware support.
  - [ ] Make `shutdown`/`reboot` actually power off/reset under QEMU: the PM1a S5 write and all reset fallbacks (FADT reset register, port 0xCF9, keyboard pulse, triple fault) currently leave the guest running — likely an AML/DSDT or PM1 register-width issue; verify with the `power.elf` mini-libc test (`make test-libmyc`).
  - [ ] Improve power-state and shutdown/reboot error handling, and evaluate AML/DSDT support.

## Concurrency and Memory

- [ ] **Add kernel mutex/locking for Ring 3 shared state**
  - [ ] Introduce a small kernel mutex/critical-section primitive (IRQ-safe on the single CPU today, SMP-ready later) and apply it to globally shared state touched by concurrent Ring 3 processes.
  - [ ] Protect FAT32/ATA globals (`g_sector`/`g_cluster`/`g_fs`/`g_cwd`), the global `sysfs_fds` table, and the user-heap free list/`user_heap_next` so a kernel-shell or syscall context cannot observe torn state when IRQ0 schedules another process mid-operation (AUDIT P1-5, P1-1).
  - [ ] Decide per-object ownership where a lock is wrong (e.g. move user-heap metadata into `struct user_mm`) and document which paths hold which lock.
  - [ ] Add QEMU coverage for concurrent Ring 3 FAT32/heap access on both vts.
- [ ] **Add an idle task and HLT-based power saving**
  - [ ] Run a dedicated idle loop that executes `HLT` when no runnable task exists instead of busy-spinning in the scheduler.
  - [ ] Ensure IRQ0/PIT and other interrupts wake the CPU reliably between sleeps.
  - [ ] Verify wake behavior and reduced power usage with QEMU tests.
- [ ] **Add SSE support**
  - [ ] Enable SSE in CR4/XCR0 as needed and validate availability (CPUID).
  - [ ] Provide aligned/unaligned load-store and arithmetic helpers for kernel and user code.
  - [ ] Add QEMU tests covering SSE context save/restore across context switches.
- [ ] **Implement SMP / multicore support**
  - [ ] Enumerate processors through MADT and start application processors.
  - [ ] Add per-CPU state, Local APIC timers, and inter-processor interrupts.
  - [ ] Add SMP synchronization primitives for the scheduler, memory manager, devices, and caches.
  - [ ] Support cross-core task scheduling and add multicore QEMU regression tests.
  - [ ] Add Hyper-Threading awareness: enumerate logical processors per core via CPUID leaf 0xB/0x1F and avoid treating SMT siblings as fully independent cores for scheduling decisions.
- [ ] **Implement swap and disk paging**
  - [ ] Define swap-space and page-state/ownership management.
  - [ ] Implement controlled page-out, page-in, and replacement policies.
  - [ ] Handle I/O failures, concurrent faults, dirty pages, and exhausted swap space.
  - [ ] Integrate only after block/page caches and reliable page-fault handling are in place.

## Networking

- [ ] **Establish a network-device layer**
  - [ ] Provide a network-device interface and support at least one network-card driver (e.g. virtio-net, e1000, or RTL8139).
  - [ ] Implement packet RX/TX paths with interrupts or polling plus driver statistics.
- [ ] **Implement link and network protocols**
  - [ ] Implement Ethernet and ARP.
  - [ ] Implement IPv4, routing, and basic ICMP.
  - [ ] Implement ICMP echo request/reply so user programs can implement `ping`.
  - [ ] Implement UDP.
  - [ ] Implement TCP state, retransmission, flow control, and connection management.
- [ ] **Add IPv6 support** (experimental)
  - [ ] Implement ICMPv6, Neighbor Discovery, and stateless autoconfiguration for a single link.
  - [ ] Add IPv6 support on top of the user-space socket interface.
- [ ] **Design the user-space socket interface**
  - [ ] Define the syscall/socket ABI for user programs.
  - [ ] Implement user-space network tools (including `ping`) and validate them with QEMU user-mode networking.
- [ ] **Implement an entropy pool and kernel PRNG**
  - [ ] Collect entropy from available sources (RDTSC jitter, RTC/interrupt timing, device timing).
  - [ ] Probe RDRAND/RDSEED via CPUID and prefer hardware randomness when available, falling back to the entropy pool otherwise.
  - [ ] Maintain a kernel entropy pool feeding a CSPRNG (e.g. ChaCha20-based) for random bytes and integers.
  - [ ] Expose randomness through a syscall or device node for user programs; document seeding and pool-health rules.

## Graphics and GUI

- [ ] **Establish a kernel graphics subsystem**
  - [ ] Abstract framebuffers and display devices; improve graphics-mode and pixel-format management.
  - [ ] Provide a unified screen/region abstraction shared by VGA text mode and VBE modes.
- [ ] **Implement window management and input dispatch**
  - [ ] Implement window management, compositing, input-event dispatch, and focus management.
  - [ ] Define a virtual-canvas or multi-window layout model for graphical output.
- [ ] **Support ANSI escape sequences on the console**
  - [ ] Parse CSI sequences (cursor position `ESC[row;colH`, erase display/line, SGR colors, scroll regions) in the VT/VBE output path so ported CLI tools render correctly.
  - [ ] Decide scope: full ECMA-48 vs a pragmatic subset; document in `docs/*/14-mini-libc` or the shell docs.
  - [ ] Unblocks flicker-free `snake.elf` (see "Fun" TODO) via cursor-addressed redraw instead of full-screen repaint.
- [ ] **Build the user-space GUI layer**
  - [ ] Provide user-space drawing/window interfaces via syscalls or shared-memory buffers.
  - [ ] Build a basic GUI toolkit or widget set and example applications.

## Executables, Security, and User-Space Ecosystem

- [ ] **Complete executable-format support**
  - [ ] Add ELF dynamic-segment, relocation, and dependency handling.
  - [ ] Support shared-library loading, symbol resolution, lifecycle, and address-space layout.
  - [ ] Define static/dynamic program compatibility and add loader tests.
- [ ] **Establish security mechanisms**
  - [ ] Define user, process, and file permission models.
  - [ ] Implement capabilities or equivalent fine-grained authorization.
  - [ ] Provide sandbox boundaries and resource limits for process/device access.
  - [ ] Security-test system calls, path resolution, shared memory, and inter-process interfaces.
- [ ] **Evaluate VT-x virtualization**
  - [ ] Check VMX support via CPUID and enable VMX operation (CR4.VMXE, VMXON region).
  - [ ] Build minimal VMCS setup to run a guest in VMX non-root operation.
  - [ ] Define goals first (e.g. userspace sandboxing vs. a full hypervisor); do not start without a concrete use case.
- [ ] **Define the user-space ABI and toolchain**
  - [ ] Design and stabilize the system-call ABI required by libc.
  - [ ] Establish a basic user-space compile, link, and packaging toolchain.
- [ ] **Implement mini-libc (`mini-libc/`, MIT licensed)**
  - [x] Syscall wrappers over the class/sub-op ABI (`syscall0`-`syscall3` in `syscall.S`; `write`/`read`/`open`/`close`, `malloc` family, `exit`, `yield`, signals all covered by the modules below).
  - [x] `string.h`/`stdlib.h` freestanding implementations (memcpy/memset/strlen/strcmp/malloc wrappers, `aligned_alloc`/`atexit`, strtol/qsort/rand, `assert.h`, `setjmp.h`, `inttypes.h`, `stdnoreturn.h`, `signal.h`, `process.h`, `console.h`; QEMU test suite in `test/mini-libc/` (15/15).
  - [x] `stdio.h` console/string coverage: `printf`/`sprintf`/`snprintf`/`puts`/`putchar`/`scanf`/`sscanf`/`getchar` with flags, width, precision.
  - [x] `stdio.h` `FILE*` streams: `stdin`/`stdout` console streams plus `fopen`/`fclose`/`fread`/`fwrite`/`fgetc`/`fputc`/`fputs`/`fgets`/`fprintf`/`fscanf`/`feof`/`ferror`/`clearerr`/`fflush` (unbuffered).
  - [x] `errno.h` (`errno` global + `E*` constants), `time.h` (UTC+8 calendar/clock over `SYS_TIME`), `fs.h`/`unistd.h` (FAT32 fd + process/path wrappers over `SYS_FS`/`SYS_PROCESS`).
  - [x] `_start` entry (`src/crt0.S`) and ELF32 link recipe so user programs compile against it.
  - [x] Validate with a hello-world ELF32 under QEMU (`examples/hello.c`).
- [ ] **Port musl libc**
  - [ ] Port musl libc and adapt its syscall layer to MyOS.
  - [ ] Validate core libc facilities (stdio, malloc, string, time) with tests.
- [ ] **Port user-space command-line tools**
  - [ ] Port and validate a set of basic command-line tools.
- [ ] **Port glibc**
  - > **Deprecated — not planned for now.** glibc's dynamic-linker, NSS, and locale architecture is far heavier than musl; revisit only if a concrete program requires glibc-only extensions.

## Installation and Media

- [ ] **OS installation with CRC32 verification**
  - [ ] Add an install path that writes the bootable image (`build/boot.img` MBR+kernel, and/or the GRUB `myos.iso`) to a target device or image file.
  - [ ] Compute CRC32 checksums over the written payload and verify them after writing, so corrupt or truncated installs are detected instead of silently booting garbage.
  - [ ] Choose the checksum carrier (metadata block inside the image vs. sidecar file) and expose a `make` target / shell command that installs and then verifies.

## Testing and Quality Assurance

- [ ] **Automate code-quality assurance (static analysis and fuzzing)**
  - [ ] Integrate static analysis for kernel C/assembly (e.g. sparse, cppcheck, or stricter compiler warnings) into `make test`/CI.
  - [ ] Fuzz filesystem parsing (FAT32 directory entries, names, corrupt sectors) with malformed disk images in QEMU.
  - [ ] Fuzz syscall-ABI inputs (bad pointers, lengths, signal numbers) from user-mode test ELFs.
  - [ ] Fuzz the shell line editor (escapes, quotes, history) and the ELF loader with generated inputs.
- [ ] **Publish `docs/` to GitHub Pages**
  - [ ] Pick a static-site generator that handles the existing `docs/en` + `docs/zh` Markdown trees with their relative cross-links (e.g. mkdocs-material with `i18n`, or a simple two-locale build).
  - [ ] Configure GitHub Pages (Actions workflow or `gh-pages` branch) so pushes to `dev`/`main` redeploy the site.
  - [ ] Verify both locales render and internal links (`06-memory-isolation.md`, `mini-libc/*.md`, etc.) resolve.

## Fun (entertainment)

- [ ] **Make `snake.elf` flicker-free**
  - [ ] Snake currently repaints via full-screen `IO_WRITE` bursts every ~120 ms. Both VGA and VBE flicker from the full repaint, but it is far less noticeable on VGA (text-mode cell writes are cheap); on VBE each cell is a glyph blit into the pixel framebuffer, so the repaint is visibly slow/flickery. VT-switch artifacts (AUDIT P3 #12) are VBE-only.
  - [ ] Fix direction: game-side diff/cursor-addressed redraw reduces work on both paths; the deeper fix is in `src/drivers/vbe.c` (cell layer / damage tracking / double-buffered commit). ANSI cursor-addressed redraw still needs console-side escape support.

## 64-bit Mode

> **Deprecated — not planned for now.** This section is kept for reference
> only; the 32-bit PAE kernel remains the target architecture.

- [ ] **Port the kernel to 64-bit long mode**
  - [ ] Replace the 32-bit PAE bootstrap with a long-mode transition (IA-32e, PML4/PDPT/PD/PT), keeping the Multiboot entry path.
  - [ ] Port kernel code to the x86-64 ABI: widen pointers, rewrite inline assembly and stack-frame contracts, and update every `include/` header.
  - [ ] Rework memory management for 64-bit address spaces (4-level paging, canonical addresses, kernel/user split), including the higher-half mapping and physical-memory bitmap.
  - [ ] Port interrupts, syscalls, Ring 3 processes, ELF loading, FAT32, drivers, and the shell to 64-bit; update all QEMU test fixtures.
  - [ ] Document the architecture delta in `docs/en`/`docs/zh` and keep both synchronized.
