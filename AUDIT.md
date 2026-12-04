# MyOS 代码审计报告（P0–P3）

- 最新全仓审计基线：第十一轮 @ `68098c7`（对该轮 HEAD 的全仓实现代码审查；本轮新增交叉审计结论并更新报告）
- 前序审计基线：第十轮 @ `58fd3e6`；合并至 `68098c7` 的引导器、FAT32、VBE/VT 等修复仍按报告中的修复状态核对
- 历史审计：第九轮复审 `65cc5b7` 信号栈与 trampoline 边界；第八轮复审 `af37f1a` 的 VT/前台门控修复；更早轮次及修复状态见下文历史记录
- 范围与方法：按 `.github/agents/my-os-kernel.agent.md` 架构约束审查 boot/汇编入口、headers、`src/`、mini-libc、用户态示例与测试覆盖；跟踪内存映射/所有权、Ring 3/syscall、FAT32/ATA、VT/VBE、ACPI 等跨层调用与错误路径，并与既有审计项逐一比对；本轮使用独立的启动/内存、进程/syscall、存储/Shell 分区复核去重
- 第十一轮验证：该轮 HEAD `make build` 通过；`make test` 实测 49/49（49 个 unittest 实例，含 shell/C 合约检查）；仓库既有报告记录 `make test-qemu`、`make test-qemu-highmem` 在前序修复基线上通过。测试通过不覆盖本轮列出的异常固件、资源耗尽、真实硬件、部分 I/O 故障注入及分区族跨进程竞争路径

## 最近提交增量复审（HEAD `7f3bfc8`）

复核最近约十六个提交中的进程 fd/cwd 隔离、用户堆页所有权与释放、FS 锁临界区、ELF 权限及 bootloader A20 变更。`make test` 53/53 通过；`make test-qemu` 全部集成场景通过。以下启动器问题未被现有测试覆盖。

### P1 新增

#### R12-P1-1 A20 哨兵检测破坏 IVT 首字节且不恢复 ✅已修

`boot/bootloader.asm` 的 `check_a20` 将物理地址 `0x00000` 写为 `0xAA`，再将 `0x100000` 写为 `0x5A`，但没有保存或恢复原值。地址 `0x00000` 是实模式 IVT 的起始字节；A20 开启时该字节最终被留为 `0xAA`，关闭时则被留为 `0x5A`。函数在后续 E820/EDD BIOS 中断之前运行，若此期间发生向量 0（除零异常），BIOS 会使用已损坏的向量；同时物理 `0x100000` 的原内容也会被覆盖。

**修复**：`check_a20` 现在先把 `[0x0000]`（IVT 首字节）和 `0xFFFF:0x0010`（线性 `0x100000`）的原始字节分别存入 `bl`/`cl`，写哨兵、判定后**两条路径统一恢复**：`bl` 写回 `[0x0000]`，`cl` 写回 `0x100000`。A20 关闭时两地址别名、`cl==bl` 同值，恢复顺序无关，不会把哨兵值留在低地址。结果用 `dh` 暂存后统一 `stc`/`clc` 返回（`xor ax,ax` 会清 CF，故不能提前置位）。验证：QEMU 下 fast-gate 与强制 KBC 两条路径均打印 `[s2] A20 on` 并完成启动；A20 关闭分支无法在 QEMU 模拟，由别名同值论证保证。

## 第十一轮增量审计（当前 HEAD）

本轮未发现可确认的正常启动路径必然死机的新增 P0。以下结论合并了分区复核；已与前序条目重复的项目标注为既有项复核，不重复计为新严重度。

### P1 新增/强化

#### R11-P1-1 FAT32 目录簇链无重复簇/簇数上界，循环链可让文件系统在关中断状态下永久运行

`src/fs/fat32_dir.c:7-27` 的目录项遍历和 `src/fs/fat32_dir.c:278-316` 的目录列表未对重复簇或超过卷簇上限的链做统一终止；`src/fs/fs_lock.c:7-17` 会在 FAT32 操作期间关中断。

损坏或恶意磁盘中的循环目录链可让 `ls`、递归复制或 `rmdir` 无限循环，并使整个内核失去 IRQ0/键盘响应。修复：所有簇链遍历统一检查簇范围、每簇只访问一次，并以卷簇上限作为硬预算。

**✅ 已修（`fix/r11-fat32-chain-bound`）**：`find_entry_in_cluster_chain`、`fat32_list_directory_impl` 补上 `fat32_cluster_limit()` 迭代上限，超限返回 -1（视为文件系统损坏）；`find_entry_by_name` 的既有上界对齐为同样的“损坏→错误”语义。其余遍历（`find_free_directory_slots`、`directory_chain_contains`、`is_empty`、`delete_contents`、`free_cluster_chain`）此前已带簇数上界。注：上界按簇数而非“每簇只访问一次”，理论上可重复访问同一簇至多 limit 次——已杜绝死循环，但未做 visited 集合去重。

#### R11-P1-2 Ring 3 的全局 fd 表和全局 cwd 不是进程私有状态 ✅已修

`src/os/syscall.c:159` 的 `sysfs_fds[]` 和文件系统全局 cwd 未绑定 PID/`user_mm`；进程退出或被 `SIGKILL` 不关闭 fd，另一个进程可复用已占用的 fd 号、继承路径偏移或受到前台进程切换后的 cwd 影响。

修复：将 cwd 和 fd 表纳入进程/`user_mm`，进程退出统一关闭并释放；相对路径解析必须使用调用进程自己的 cwd 快照。

**复核修复**：`struct user_mm` 新增 `fs_cwd[128]` 与 `fs_fds[USER_FS_MAX_FDS=8]`（`struct user_fs_fd`，仅存解析后绝对路径+偏移，无内核句柄），`paging_mm_create` 初始化为 `/`+空表。`syscall.c` 删除全局 `sysfs_fds[]`，`sysfs_fopen/fread/fwrite/fd_index/resolve_path` 全部改用 `ring3_current_mm()` 的私有表；`FS_GETCWD`/`FS_CHDIR` 直接读写 `mm->fs_cwd`（CHDIR 先解析+验证目录再写回归一化绝对路径）。`fat32.c` 的 `fat32_resolve_path_impl` 增加显式 cwd 参数，新增 `fat32_resolve_path_in`；`g_cwd` 保留给内核 shell（ring0 单线程上下文）。`release_process_resources` 在 `paging_mm_release` 前调用 `sysfs_close_all(mm)` 清空 fd 表；cwd 内联于 mm 随释放回收。`PROC_EXEC` 的路径解析改用调用者 mm 的 cwd。验证：`make test` 53/53、`make test-qemu` ALL PASS（fsdemo.elf 的 open/write/stat/read/cwd/exit 全链路覆盖）。遗留：新进程 cwd 恒为 `/`（PROC_EXEC/elf_run 不继承父进程 cwd）；fd 无 fork 继承语义。

#### R11-P1-3 堆和缺页语义允许任意合法堆 VA 被 demand-map 为可写页（强化既有 P2-3）✅已修

`src/arch/x86/trap.c:18-31,64-65` 对整个 `[USER_HEAP_START, USER_HEAP_END)` 使用地址范围判断；只要地址落在堆范围且当前进程存在，缺页即建立可写页，没有分配块位图或页面所有权校验。

已释放页、未分配间隙和跨进程地址混淆都可被写成有效映射，掩盖 UAF/野指针并可能提前触发内存耗尽。修复：在每进程元数据中记录已提交堆页，只允许 live heap node 的已分配页范围 demand-map。

**复核修复（dev）**：`syscall.c` 新增 `user_heap_node_contains(mm, addr)`——遍历 `mm->heap_list`，要求 `node->free == 0` 且 `addr` 落在 `[start_addr, start_addr + pages*PAGE_SIZE)` 内——并导出 `sys_user_heap_allocated()`；`trap.c` 的 `isr14_handler` 许可判定由 `sys_user_heap_contains`（纯范围）改为 `ring3_user_range_permitted() || sys_user_heap_allocated()`：野指针/已释放堆 VA 现在走 "Illegal user page fault" 杀进程，不再获得新页。验证：`fault_demo.asm` 新增 FAULT_MODE=4 → `heapu.elf` 写 `[0x30000000]`（堆范围内但从未分配）被杀；oom.elf 改为排空 PMM 后向下增长栈制造 OOM（不再触碰未分配堆 VA），"Out of memory for user page" 路径保留。`make test` 53/53、`make test-qemu` ALL PASS。附带修复：新增 heapu.elf 使根目录 16 槽写满，`fat32_image.py` 新增 `grow_root_dir()` 给根目录链扩 4 个簇（mkfs.fat 默认只给 1 簇）。

#### R11-P1-4 用户态页表未启用 NX/XD，栈和堆可执行 ✅已修

`src/mm/paging.c:359-397` 创建 PTE 时没有 NX 位；`src/os/ring3.c:217-218` 和 `src/os/syscall.c:285-286` 未为栈/堆设置独立执行权限。

修复：在 PAE 页表项中实现 NX，只有 ELF 可执行 PT_LOAD 获得可执行权限，栈、堆和数据页统一设为 NX。

**复核修复（feature/r11-nx-protection）**：新增 `src/arch/x86/cpu.c` 探测 CPUID.80000001H:EDX[20] 并置位 EFER.NXE（MSR 0xC0000080 bit 11）；`paging.h` 新增 `PAGE_NX`（0x400），`paging_mm_map` 在 `paging_user_nx_enable()` 已 arm 后才向 PTE 写 PAE_NX（bit 63）——NXE 未启用时该位是 reserved，直接写会触发 reserved-bit fault（实测栈页首次访问即死循环）。`elf.c` 按页判定：默认 NX，被 PF_X 的 PT_LOAD 覆盖则清 NX（exec+data 共享页按可执行处理）；用户栈首末页、按需扩展（trap.c demand-map）、堆分配/恢复（syscall.c）、信号帧页（ring3.c sig_ensure_user_page）全部 PAGE_NX；`user_entry` 借用代码页与 sigreturn trampoline 保持可执行。`isr14_demand_map` 增加"PTE 已存在则拒绝"守卫，消除 reserved-bit fault 下的活锁。QEMU 默认 qemu64 不报 NX，`qemu_session.py` 与 Makefile 各 run 目标统一 `-cpu qemu64,+nx`（`QEMU_CPU` 可覆盖）。验证：`nxdemo.elf` 栈溢出现打印 NXDEMO-ARMED 后触发 User protection violation 被杀死，[HACKED] 不再出现（check_nx_stack_exec 已反转断言）。遗留：内核自身页仍全部可执行（无 supervisor NX），PAE_NX 仅作用于 user_mm PTE。

### P2 新增

#### R11-P2-1 Ring 3 shell 的 `cp file file` 会先 unlink 源文件再读文件

`src/shell/shell_ring3.c:577-585` 的 `copy_file` 打开源文件后直接 unlink 目标路径；目标等于源时，后续读取因相同路径已被删除而失败，原文件被破坏。

修复：规范化并拒绝完全相同的源/目标；同一文件的 `.`/`..`、重复斜杠形式也应在归一化后比较。

**✅ 已修（`fix/r11-cp-same-file`）**：`copy_file` 在 `fs_unlink(dst)` 前用 `path_absolute()` 归一化比较 src/dst，相同则打印 "src and dst are the same file" 并返回 -1，覆盖 `cp` 和 `cp -r` 的文件复制分支。`mv` 不经过 `copy_file`，而是调用 `fs_rename`/`fat32_move`；`fat32_move_impl` 会比较源和目标目录项位置，若两者相同则返回 -1，故同路径 `mv` 不会改写数据。

#### R11-P2-2 Ring 3 recursive copy 的路径 containment 可被等价路径绕过

`src/shell/shell_ring3.c:151-155,958-963` 的 `path_within()` 只做字符串前缀检查，没有先归一化 `./dir/sub` 等等价路径。

修复：先将源、目标归一化为绝对路径，再判断目标是否位于源目录内部；递归复制仍应保持目录深度和条目数有界。

#### R11-P2-3 Ring 3 shell 的目录截断可被静默为成功（强化既有 P2-5）

`src/os/syscall.c:432-445,1028-1045` 的 readdir staging 为固定 4096 字节；`src/shell/shell_ring3.c:40,537-560` 的目录条目缓存也有固定上限。超限时尾部条目被丢弃，调用方无法区分目录结束与缓冲截断。

修复：提供 truncated/overflow 返回码或分页接口；`cp -r`、`rm -rf`、`mv` 等遇到截断必须失败，而不是报告成功。

#### R11-P2-4 ATA 未拒绝超过 LBA28 的扇区地址

`src/drivers/ata.c:96-108,121-130` 接受超出 28 位寻址范围的 LBA，请求中的高位在寄存器编码中被丢弃或遮蔽，可能将写操作别名到低地址扇区。

修复：发命令前校验完整扇区范围满足 `lba <= 0x0FFFFFFF`，否则返回明确错误。

**✅ 已修（`fix/r11-ata-lba28`）**：`ata_read_sectors`/`ata_write_sectors` 在触碰寄存器前统一校验 `lba < 2^28` 且 `lba+count <= 2^28`（减法形式防回绕），越界返回 -1；原 `g_sector_count` 容量检查保留作第二道闸。

#### R11-P2-5 ELF 重叠段可能把只读页面提升为可写

`src/os/elf.c:70-82` 按 `PT_LOAD` 循环逐页合并权限；text/rodata 与 writable segment 共用一个物理页时，可由 writable 段提升整页 PTE。

修复：拒绝重叠，或按页精确合并权限，保证只读段不会被同页可写段提升。

#### R11-P2-6 前台进程控制未绑定调用进程的 VT

`src/os/ring3.c:478-510` 和 `src/os/syscall.c:844-860` 的 `PROC_SET_FG` 接受任意 PID，调用方无需属于目标 VT。

修复：要求调用进程与目标进程属于同一 VT，或仅允许内核 shell/supervisor 指定跨 VT 前台状态。

#### R11-P2-7 ACPI 64 位地址在部分路径仍截断为 32 位

`src/drivers/acpi.c:254-260,273-278,298-306` 对 XSDT、ACPI 表和 GAS 扩展地址的高 32 位处理不完整；固件表或寄存器位于 4 GiB 以上时会映射错地址。

修复：保留并校验地址的高低 dword，拒绝无法在支持范围内映射的地址，并通过 64 位表项读取。

#### R11-P2-8 VBE 小尺寸模式、滚动复制和 VT backing 失败未形成统一失败闭环

`src/drivers/vbe.c:220-225,251-260` 在高度小于字符高度时可能得到零行并执行回绕；`src/drivers/vt.c:195-203,336-349` 在 backing 分配失败后仍可能残留 shell spawn/VT switch 状态。

修复：拒绝低于一行字符的 framebuffer 模式；滚动前校验源/目标矩形；VBE/VT 任一 backing 显存映射失败时统一回退文本模式或禁用切换。

### P3 增量

1. `src/drivers/pit.c:10-16` 未校验 `hz==0` 或过高频率，零频率可产生除零/除数零。修复应把 divisor 钳制到 1–65535 并拒绝不支持值。
2. `src/drivers/pic.c:30-40` 的 `pic_set_mask/pic_clear_mask` 未对 IRQ 范围做整体校验，非法 IRQ 可错误操作另一位或控制器。
3. `src/drivers/keyboard.c:135-145` 的控制器应答等待、`src/drivers/rtc.c:13-18,49-61` 的 UIP 循环仍可无限等待，建议统一超时。
4. ~~`src/drivers/ata.c` 的扇区读写需要在内部统一限制 count 与 LBA28 上界，不能只由调用方判断。~~ ✅ 已由 `fix/r11-ata-lba28` 修复。
5. `src/shell/shell_ring3.c:922-938` 的 `write` 先 unlink 后写，空内容或 write 失败时可能删除已有文件，需事务化替换。

## 严重度定义

- **P0 必坏**：现有正常路径必然损坏/死机。
- **P1 可能坏**：特定但合法/可达输入会损坏、泄漏内核信息或 panic。
- **P2 隐患**：正确性/一致性/可维护性风险，当前测试未覆盖或需要边界条件触发。
- **P3 风格**：健壮性、命名、注释、非关键边界。

状态：✅ 已修复 / ⬜ 未修复。

---

## P0

### P0-1 yield 重启把中止返回值写进 frame eax 槽，`int 0x80` 以错误 class 重触发，阻塞输入进程必然报错刷屏 ✅（`8a6cf95`，调试期发现非审计条目）

`src/os/syscall.c` `sys_keyboard_wait_yield` 原把 `frame->eip` 无条件回退 2 字节使 `int 0x80` 重启，但 `boot/interrupt.asm` 的 syscall 桩在 `syscall_switch_frame` 分流**之前**总执行 `mov [esp+44], eax`，把 handler 返回值（-1/0）写进保存帧的 eax 槽。进程恢复后 eax=返回值而非 SYS_* class，重执行的 `int 0x80` 走 default 立即返回——`IO_READ`/`IO_GETCHAR` 每次 yield 恢复都得到一次假返回，用户态进入"阻塞→yield→假 EOF→报错→再阻塞"循环（实测 guess_number 每 timer tick 一条 "Invalid input"）。且 yield 失败时 eip 已回退，后续正常返回也会多触发一次 `int 0x80`。

修复：yield 成功后才回退 eip；`sys_gets` 区分 yield(2)/信号中止(1)；IO_READ/IO_GETCHAR 在 yield 路径返回 `klass`，使重启的 `int 0x80` 以原 class+op+args 重新分发；yield 仅在 `i==0` 时进行，避免行中重启丢已消费字符。

### P0-2 `sys_gets` 在 fatal 信号终止后仍写用户 buf，内核 CR3 下用户 VA 写 fault → 误报 "Out of physical memory" panic ✅（`8a6cf95`，调试期发现非审计条目）

`sys_gets` 的 `sys_signal_check`→`sys_signal_fatal_abort`→`ring3_terminate_current` 已把 CR3 切到内核页表、释放进程 mm、`current_process=-1`，随后代码继续执行 `buf[i]='\0'`——在内核 CR3 下写用户 VA（如 mini-libc `in_buf`/`.bss`），触发 supervisor 写未映射页 fault（error=0x2）。isr14 中 `sys_user_heap_contains` 是纯地址范围检查（`0x01000000`–`0x40000000`，覆盖镜像地址），判 permitted=1；`isr14_demand_map` 因 `ring3_current_mm()==NULL` 失败，走到 `panic_blue_screen("Out of physical memory")`——文案误导，实际是 CR3 状态错误。任何阻塞在 `IO_READ`/`IO_GETCHAR`/`sys_gets` 时收到致命信号（Ctrl+C 自投 SIGINT、SIGKILL）必现。

修复：`syscall_exit_frame != 0`（fatal abort 已切内核 CR3）时跳过 `buf` 写入；同时在 agent.md 记录"terminate 后禁止触碰用户内存"约束。

---

## P1（可能坏）

### P1-1 用户堆元数据全局共享，但虚拟地址空间是每进程私有的 ✅（`b101c39`）

`src/os/syscall.c:126-285`：`user_heap_next` 与 `user_free_list` 是全局变量，而 `user_alloc/user_free/user_realloc` 使用的是 `ring3_current_mm()` 的私有 `user_mm`。

- 进程 A `MEMORY_FREE` 后，`user_free_list` 指向 A 地址空间中的 `user_block`；进程 B `MEMORY_MALLOC` 复用时，`user_find_free/user_restore_pages` 在 B 的 CR3 下解引用该用户虚拟地址。若 B 未映射同一 VA，会被 `isr14` demand-map 成全零页（`src/os/trap.c`），读到 `pages=0,next=0`；若 B 恰好映射了同 VA，则读到无关数据。
- `user_heap_next` 全局递增使各进程堆 VA 不复用，浪费 1 GiB 用户地址空间；但真正危险是 free list 跨 mm。
- `user_free` 只校验 `magic/free`，不校验 `block->pages` 上界、`address+pages*PAGE_SIZE<=USER_HEAP_END`，也不校验页是否属于该 block；`paging_mm_unmap`（`src/mm/paging.c`）未像 `paging_mm_get_phys` 那样检查 `USER_MM_SPACE_LIMIT`，对 `>=0x40000000` 的地址会按 `&0x1FF` 回绕到 pd0/pt0，可能误清低地址映射。

- 修复（`b101c39`）：`struct user_mm` 新增 `user_heap_next`/`user_free_list`（`user_block` 前置声明保持 opaque），`paging_mm_create` 按 mm 初始化；`user_alloc`/`user_find_free`/`user_remove_free`/`user_restore_pages`/`user_free`/`user_realloc` 全部改为显式传 `mm`（SYS_MEMORY 分发处取一次）；`user_free` 增加 `block->pages==0 || block+pages*PAGE_SIZE>USER_HEAP_END` 上界拒绝。QEMU 新增 `heap.elf` 双 vt 并发场景验证隔离。`paging_mm_unmap` 的 `USER_MM_SPACE_LIMIT` 检查未动（遗留）。

影响：多 Ring3 进程同时使用 mini-libc 堆时可能映射错误页、泄漏 PMM 页或破坏其它进程堆。建议：把 user heap free list/next 放进 `struct user_mm`（或按 mm 分链），并在 `user_free/user_realloc` 校验 block 范围、pages 上界与 `USER_HEAP_END`，同时给 `paging_mm_unmap` 补 `virtual_addr < USER_MM_SPACE_LIMIT` 检查。

### P1-2 `user_realloc` 在校验前解引用用户可控指针 ✅

`src/os/syscall.c` `user_realloc`：修复后三重防护——①入口 `size > USER_HEAP_END - USER_HEAP_START` 拒绝（同 P1-6）；②`ptr` 范围检查（`[USER_HEAP_START + sizeof(user_block), USER_HEAP_END)`）在读 `block->magic` 之前，与 `user_free` 契约对齐；③`copy_size` 不再信 `block->size`/`block->pages`（用户可伪造），改按 `min(block->size, size)` 后再用块范围钳制到 `USER_HEAP_END` 的实际容量截断。kfault.elf 载体已改为 free-list `next` 伪造（见 P1-7），panic 消息不变（`Illegal kernel page fault`）。

### P1-3 `krealloc` 缺少与 `kmalloc` 相同的 `size` 上限检查，可回绕出巨大 `block->size` ✅（`2d75e54`）

`src/mm/heap.c:157-163` `kmalloc` 有 `requested > 0xFFFFFFFFU - sizeof(struct heap_block)` 保护；`src/mm/heap.c:212-235` `krealloc` 在 `requested != 0` 后直接 `heap_pages_for_size(requested)`，没有该上限。

- `requested` 接近 `0xFFFFFFFF` 时，`heap_pages_for_size` 内部 `size + sizeof(struct heap_block)` 回绕，`new_pages` 可能很小；若 `new_pages <= block->pages`，走 `block->size = requested` 的收缩分支并返回原指针。此后 `copy_size = min(block->size, requested)` 可把 `requested` 当作有效大小，后续 `krealloc`/`memcpy` 会按远超实际分配的大小读写内核堆。
- 当前调用方可信，属于潜在内核堆溢出。建议：`krealloc` 入口复用 `kmalloc` 的上限判断，或让 `heap_pages_for_size` 返回 0/失败。
- 修复（`2d75e54`）：`krealloc` 在 `requested != 0` 分支后加与 `kmalloc` 相同的 `requested > 0xFFFFFFFFU - sizeof(struct heap_block)` 上限检查，超限返回 0。

### P1-4 ELF 装载把合法 `PT_LOAD` 接受到 3 GiB，但 `user_mm` 只映射低 1 GiB，段 `>=0x40000000` 会在切 CR3 后 memset 触发内核保护错误 ✅（`9c557b3`）

`src/os/elf.c:41-49` 用 `USER_SPACE_END`（`0xC0000000`）校验 `vaddr/memsz`；`src/mm/paging.c` 的 `paging_mm_map` 对 `virtual_addr >= USER_MM_SPACE_LIMIT`（`0x40000000`）直接拒绝映射，但 `elf32_load` 不检查每页 `paging_mm_map` 是否成功。

- 恶意/畸形 ELF 只要 `PT_LOAD.vaddr` 落在 `[0x40000000,0xC0000000)`，`image_start..image_end` 会包含未映射页；`elf32_load` 切到目标 CR3 后 `memset`（`src/os/elf.c:81-85`）以 CPL0 访问未映射用户页，`isr14` 判为非法内核访问并 `panic_blue_screen`。
- 跨 `0x40000000` 边界的镜像同样会在高半段 memset 时 panic。建议：ELF 校验与 `ring3_user_range_permitted` 统一使用 `USER_MM_SPACE_LIMIT`，并逐页确认 `paging_mm_map` 成功。
- 修复（`9c557b3`）：`PT_LOAD` 的 `vaddr/memsz` 与 `entry` 校验统一收敛到 `USER_MM_SPACE_LIMIT`（1 GiB）；逐页 `paging_mm_map` 后用 `paging_mm_get_phys` 确认映射成功，失败释放物理页并返回 -8。QEMU 实测：vaddr=`0x50000000` 的畸形 ELF 被 `run` 拒绝（"Unable to load or run"），内核存活无 panic。

### P1-5 FAT32/ATA 全局缓冲与 fd 表非重入，IRQ0 可在 kernel shell FAT 操作中途切到 Ring3 进程再进入 FAT32 ✅已修

`src/fs/fat32_core.c:6-8`：`g_sector/g_cluster/g_fs` 是全局静态缓冲；`src/os/syscall.c:108-116` `sysfs_fds` 也是全局 fd 表；`g_cwd`/FAT32 路径状态同样全局共享。

- 用户态 FAT32 syscall 期间，IRQ0 打断的是内核态 syscall 代码，其 IRQ0 `frame->cs` 为内核 CS，`ring3_timer_switch` 会原地返回、不会切走；但 **kernel shell / supervisor 上下文**（`current_process < 0`）执行 `cmd_ls/cat/cp/run/disk` 时，IRQ0 可以切到 READY 的 Ring3 进程。该进程随后可通过 syscall 再进入 FAT32，覆盖 `g_sector/g_cluster/g_fs/g_cwd/sysfs_fds`；回到被抢占的 kernel shell 后继续使用已被覆盖的簇缓冲/目录状态。
- 触发条件不是理论性的：vt0 回退到 ring0 shell 时，vt1 的 shell3 仍可能 READY/RUNNING；或 supervisor 空闲时其它 vt 有活动进程。`vt_spawn_shell` 已特意关中断规避同类问题（`src/drivers/vt.c:149-158`），但 kernel shell 的 FAT32 命令没有等价保护。
- 建议：给 FAT32/ATA 操作加“非重入”保护（如全局 FS 锁 + IRQ 关闭临界区），或把 `g_sector/g_cluster` 改为调用方提供的缓冲；至少在 kernel shell 的 FAT32 命令入口保存/恢复共享状态并关中断。

- 修复：新增 `src/fs/fs_lock.c` 深度计数 cli 锁（最外层 `fs_lock_enter` 保存 EFLAGS 并 `cli`，嵌套调用仅 depth++，最外层 `fs_lock_leave` 恢复 IF）——锁粒度精确等于单次 FAT32 操作，内部无 schedule/yield 点，不会跨上下文持锁。15 个公开 `fat32_*` 入口（fat32.c 11 个 + fat32_dir.c 4 个）改为 `*_impl` 静态实现 + 薄 wrapper 持锁；`syscall.c` 的 SYS_FS 内层 switch 抽为 `sys_fs_dispatch()` 整体持锁（顺带保护 `sysfs_fds` fd 表与 `sysfs_readdir_ctx` 回调上下文这两个同样全局的共享态）。`fat32_init`/`fat32_mounted` 为启动期/只读标志不包。两条测试契约改指 `_impl` 名。`make test` 47/47、`make test-qemu` ALL PASS（全部 FAT32 cp/mv/rmdir/LFN/readdir 场景在锁下实测）。

### P1-6 `user_pages_for_size`/`pages*PAGE_SIZE` 32-bit 回绕，`MEMORY_MALLOC` 巨值返回 `pages=0` 的块 ✅

`src/os/syscall.c` `user_alloc`/`user_realloc`：`user_pages_for_size(size) = (size + sizeof(user_block) + PAGE_SIZE-1)/PAGE_SIZE` 全程 32-bit。`MEMORY_MALLOC(0xFFFFFF20)` 级别的 size 使 `size+20+4095` 回绕，`pages` 算出 0 → 分配循环一次不跑 → 返回 `pages=0`、`size=huge` 的 block；mini-libc 随后 `calloc`/`realloc` 按 huge size memset/memcpy → demand-map 至 PMM 耗尽挂死（实测 `malloc(0xFFFFFF00)` 返回 `0x1000028` 非空）。`user_realloc` 同型：`user_pages_for_size(size)` 回绕为 0 时 `0 <= block->pages` 恒真，走"收缩"分支把 `block->size` 刷成 huge 值。

- 修复：`user_alloc`/`user_realloc` 入口拒绝 `size > USER_HEAP_END - USER_HEAP_START`（堆总跨度 ~1008 MiB，任何更大 size 本就不可能满足）；此后 `size+header+pad` 与 `pages*PAGE_SIZE` 均不再回绕，既有 `USER_HEAP_END` 边界检查恢复有效。QEMU 实测 `malloc/calloc(0xFFFFFF00)` 返回 NULL+ENOMEM。
- 遗留同类：free-list 元数据信任问题单独立项为 P1-7。

### P1-7 free-list 元数据存放在用户可写堆页，内核遍历零校验 ✅已修

`struct user_block`（magic/size/pages/free/**next**）位于用户可写堆页内。`user_find_free`/`user_remove_free`/`user_restore_pages` 遍历 `block->next`、读取 `block->pages` 时**零校验**：用户 free 一个块后覆写其 `next` 为任意地址，下一次 `MEMORY_MALLOC` 让内核解引用 → `Illegal kernel page fault` panic（kfault.elf 现用此路径做 panic demo）。`user_free`/`user_realloc` 虽有 magic+范围校验，但只能挡"块头不在堆内"，挡不住"next 指向堆内未映射页/伪造 pages"。

修复（已落地）：`struct user_block` 及页内头整体删除，改为内核侧 `struct user_heap_node`（start_addr/pages/size/free/next/free_next，定义于 `include/mm/paging.h`），由 `kmalloc` 分配、挂在 `user_mm.heap_list` 上；`MEMORY_MALLOC` 返回页对齐的数据区起始地址（不再含块头）。`user_free`/`user_realloc` 按 `start_addr` 精确匹配节点，找不到或已释放则静默返回；释放的块所有页面（含首页）unmap 并归还 PMM（后续加固：原"保留首页映射"会让野指针对已释放首页静默写入，现已全部切断），节点保留作缓存并单独挂入每进程 `free_list`，复用时 `user_restore_pages` 从 page 0 起恢复全部映射，避免分配时扫描所有历史活块。`paging_mm_release` 在进程退出时遍历 `heap_list` 逐个 `kfree`（用户页由既有 PTE 遍历释放）。`user_realloc` 的拷贝上限改用内核可信的 `node->size`（≤ 块容量）。panic 测试载体随之失效：`kfault.elf`（fault_demo mode 4）已从 `fault_demo.asm`/`fat32_image.py` 移除，改由 `KERNEL_PAGEFAULT_DEMO=1` 构建的专用内核在 ring0 主动解引用 `0xDEADBEEF` 触发同一 `Illegal kernel page fault` panic 路径（`run_qemu_integration.py` 自动构建 `build/kfault-test/myos.bin`）。遗留说明：`heap_list` 节点数随进程历史分配数增长（每个曾分配过的 VA 区间一个节点），进程退出时统一回收，无泄漏。

故障路径复核：`paging_mm_map` 现返回映射成功/失败；新分配页映射失败时释放当前物理页、回滚本次已映射页并释放元数据节点。复用空闲块时任何页面分配/映射失败都会令分配失败、解除该空闲块已恢复的映射并保持节点空闲，不会把未完整映射的块交给用户；该路径加入内存契约测试。

---

## P2（隐患）

### P2-1 `IO_READ/IO_WRITE` 只接受“已映射”页，未 demand-map 的用户栈页会被拒绝 ⬜

`src/os/syscall.c:291-332`：`sys_user_buffer_ok/sys_copy_user_string` 用 `paging_mm_get_phys` 实际映射检查，而不是 range permission。Ring3 栈只预映射顶页（`src/os/ring3.c` schedule 路径），更低栈页靠 `isr14` demand-map。结果：指向合法但尚未触碰的栈缓冲区会返回 `-1`，而不是先 fault-in。

建议：要么文档化“syscall buffer 必须已提交”，要么在 buffer 校验中允许 `ring3_user_range_permitted` 的栈/镜像页并由复制路径处理缺页（注意不能在内核态 memcpy 缺页）。

### P2-2 未注册异常仍 `cli/hlt`，不走 `panic_blue_screen` ✅

`src/arch/x86/idt.c`：默认 handler 对未单独实现的异常/IRQ 直接停机；`isr14` 非法内核访问会 panic，但 `#GP/#UD/#NM` 等仍静默挂起。

- 修复：`default_handler` 改为构造 `struct registers`（int_no=0xFFFF、err_code=未知、eip/cs/eflags 取自 CPU 入栈帧）后走 `panic_blue_screen`。注意带错误码的向量帧布局不同，打印的 eip 可能是错误码——仍远好于无声死机。

### P2-3 `isr14` demand-map 对整个用户堆区一律 RW 映射，掩盖 UAF/野指针 ⬜

`src/os/trap.c`/`src/mm/paging.c`：`sys_user_heap_contains` 命中 `0x1000000..0x40000000` 即分配并映射 RW 用户页，不区分该 VA 是否由 `user_alloc` 分配、是否属于当前 block、是否应为只读。后果：

- 对已释放/未分配堆 VA 的访问不会 fault，破坏 `free=1` 语义；
- 读错误用 `MEMORY_*` 前先 fault-in 的零页会通过 `sys_user_buffer_ok`，把“未提交”变成“已映射”；
- 与 P1-1 叠加，跨进程 free list 解引用会静默建零页。

建议：demand-map 至少区分 stack/image/heap subrange，或记录“已提交堆页”位图，仅允许已分配页 fault-in。

### P2-4 `paging_map_page`/`paging_mm_map` 无条件覆盖已有 PTE，且不拒绝 2 MiB 大页 ✅

`src/mm/paging.c`：内核 `paging_map_page` 与用户 `paging_mm_map` 都直接写 `pt->entries[pt_index]`，不检查旧 PTE；当 PDE 已是 `PAE_PAGE_SIZE` 大页时，`paging_map_page` 会把 PDE 值当 PT 物理地址写 PTE，破坏映射。

- 修复：两函数在写 PTE 前检查 `PAE_PRESENT` 已置位则拒绝（serial 打印告警，重映射须先 unmap）；`paging_map_page` 额外在把 PDE 当 PT 映射**之前**拒绝 `PAE_PAGE_SIZE` 大页。`mm_ensure_pt` 原本已拒绝大页 PDE，用户侧无需改动。全部调用点（trap demand-map、user_alloc/restore、elf、sig trampoline/stack、vt/vbe/acpi/heap 内核映射）均不依赖覆盖语义，QEMU 全套通过。

### P2-5 全局 `sysfs_fds` 不回收、`FS_READDIR` 4 KiB staging 截断、`FS_READ/FS_WRITE` 每次整文件重读 ⬜

`src/os/syscall.c:108-116,334-453`：

- fd 表只有 8 项且进程退出不清理（`release_process_resources` 未见关闭 fd）；fd 号在进程间共享，PID 复用/多进程会看到彼此 fd。
- `FS_READDIR` 用固定 `kmalloc(4096)` staging，目录列表超长时 `sysfs_readdir_cb` 静默丢弃尾部记录（`ctx->len+need>cap` 直接 return），调用方无法区分“目录结束”与“被截断”。
- `sysfs_fread` 每次 `FS_READ` 都 `fat32_read_file` 整文件到 1 MiB 内核缓冲再拷贝 chunk；`sysfs_fwrite` 每次都整文件读出-拼接-整文件写回。chunked I/O 是 O(file_size) 每次，`cat`/`write` 大文件退化为 O(n²) 磁盘 IO。

建议：fd 表挂到 `user_mm`/进程并在 release 时关闭；readdir 返回“是否截断”；read/write 维护文件偏移的流式路径或缓存簇链。

### P2-6 FAT32 move/delete 仍先释放簇链再删目录项，失败会留下悬空目录项 ⬜

`src/fs/fat32.c`/`src/fs/fat32_dir.c`：`fat32_move` 删除目标项后再插入源项；`fat32_delete_file`/`fat32_remove_directory_internal` 先 `free_cluster_chain` 再 `mark_entry_*_deleted`。若目录项更新失败（FAT 写错、目录满、断电窗口），目录项仍指向已释放簇，后续访问得到 BAD/FREE 链。

N3 已修“覆盖写先建新链后放旧链”，但 delete/move 的顺序仍是非事务性的。建议：删除路径改为“先标记删除/改名，成功后释放簇链”，或失败时回滚 FAT 项。

### P2-7 `allocate_cluster` 对每个候选簇都重读 FAT，整体 O(n²) ⬜

`src/fs/fat32_core.c:86-100`：线性扫描 + 每簇 `fat_next_cluster`（读一个 FAT 扇区）+ `fat_set_cluster`（再读写 FAT/备份）。大 FAT32 卷分配/扩容会非常慢。

建议：缓存 FAT 空闲提示/按 FAT sector 缓存扫描，避免每簇重复读盘。

### P2-8 `paging_mm_create` 对低 4 MiB borrowed 页建立失败时静默 `continue`，返回不完整 mm ✅

`src/mm/paging.c`：创建用户 mm 时复制低身份页为 borrowed；`mm_ensure_pt` 失败只 `continue`，最终仍返回 `mm`。

- 修复：`mm_ensure_pt`/`paging_map_physical` 任一失败走 `mm_fail`——释放已分配的 PT 页、清空 slot、`in_use=0`，继续尝试下一个槽位；全部失败返回 NULL。不会再发出缺低半映射的半成品 mm。

### P2-9 `vt_alloc_fb` 中途分配失败会泄漏已映射页，且映射失败不回滚 ⬜

`src/drivers/vt.c:285-300`：若 `pmm_alloc_page` 中途失败，函数直接返回，之前已映射的物理页既未记录也未回收；该分支发生在 `fb_ready` 置位前，因此 `fb_ready` 不会因此错误置位。另因 `paging_map_page` 无返回状态且调用方不验证映射，映射失败也未触发回滚，最终 `memset` 可能写入未映射的 backing store 并造成内核页故障。

建议：失败路径按已映射页数 unmap+free；验证映射全部成功后再置 `fb_ready`。

### P2-10 扫描码集 2 的修饰/锁定键释放处理顺序错误 ⬜

`src/drivers/keyboard.c:196-264`：`0xF0` 只置 `release=1` 后 return；下一字节若是 Shift `0x2A/0x36`、Caps `0x3A`、Num `0x45`、Ctrl `0x14`，会先命中“按下/切换”分支并 `return`，根本走不到 `current_scancode_set==2 && release` 的丢弃逻辑。结果：set2 下松开 Shift 会把 `shift_pressed` 再置 1（卡住），Caps/Num Lock 断码会再次翻转。

默认 set1 不受影响；启用 `SCANCODE_SET=2` 时输入状态损坏。建议：在处理任何 set2 断码前先检查 `release` 前缀并消费整组断码。

### P2-11 `sysfs_fwrite` 的 `fd->offset` 与全局文件大小语义在多进程/多 fd 下不一致 ⬜

`src/os/syscall.c:422-453`：`FD` 只存 `offset/size/path`，`FS_WRITE` 永远“读整文件-按 offset 拼接-写整文件”。两个 fd 指向同一文件、或文件被其它进程改写后，`old_size/needed` 会按当前文件而非打开时快照计算，可能覆盖并发写入；`fd->size` 在 `FS_READ` 后被更新但 `FS_WRITE` 不用它判断 EOF/截断。

与 P2-5 的全局 fd 表叠加，属于一致性风险。建议：fd 增加 open 时 size/flags 快照或改为真正的文件偏移写路径。

### P2-12 Ring3 shell 内建文件命令不可中断，`cat`/`write`/`cp` 大文件实际卡死 ✅已修（部分）

用户实测（`make run-disk`，`/boot/kernel` 5.7 MB 与各 `.elf` 均可读）：`cat /boot/kernel` 卡死且 Ctrl+C 无法中断。

机制有两层：

1. **SIGINT 只在 `read_line` 里被消费**。`src/shell/shell_ring3.c:1001` 安装 `signal(SIGINT, on_sigint)`，handler 仅置 `got_sigint` 标志（`:54`），该标志只在 `read_line` 的 `con_getchar` 等待循环中检查（`:295` 一带）。`cmd_cat`/`cmd_write`/`cmd_cp` 等内建命令在**同一 shell3 进程内**执行长循环，全程不轮询 `got_sigint`——Ctrl+C 的 SIGINT 被 handler 吞掉只置标志，命令继续跑，体感"无法中断"（cat 结束后标志可能在下一次读行时才表现为一次 `^C`）。内核态长操作（`fat32_read_file`）期间信号同样只能等 syscall 返回才投递。
2. **大文件 I/O 被 syscall 放大成实际卡死**。`cmd_cat`（`shell_ring3.c:773`）无内核 `cmd_cat`（`shell.c:476`）那样的 `fat32_stat`+64 KiB 截断保护：`/boot/kernel` 5.7 MB 超 `FAT32_MAX_FILE_SIZE`(1 MiB)，`fat32_read_file` 每次 `fs_read` 都整文件重读（P2-5），~256 次 fs_read × 每次 1 MiB 磁盘读 + kmalloc/memcpy/kfree；输出侧 `fwrite→file_putc_raw` 是**每字符一次 `IO_WRITE` int 0x80**（`mini-libc/src/stdio.c:18`），~1 MiB 二进制刷屏 = 百万次 syscall + VGA cell 渲染。小 `.elf`（30–48 KB）能读完但同样二进制刷屏。`write`/`cp` 走 `fs_write→sysfs_fwrite` 的"读整文件-拼接-写整文件"（P2-5/P2-11），对大目标同样退化。

建议方向：内建长循环命令统一在迭代间检查 `got_sigint`（或抽出 `check_sigint()` 在 fs_read/fs_write/fwrite 边界调用）；`cmd_cat` 对齐内核版 stat+截断提示；中期仍依赖 P2-5 的真偏移读写路径根治 O(n²)。

**修复（已落地，部分）**：`cmd_cat` 入口 `fs_stat` 拒绝 >1 MiB 文件（对齐 `FAT32_MAX_FILE_SIZE`），读循环每次迭代检查 `got_sigint` 并中断返回；`rm_recursive` 逐项递归前检查 `got_sigint`。`cmd_write`/`cmd_cp`/`cp -r` 的长循环仍未轮询该标志，属剩余缺口。`make test` 47/47、`make test-qemu` ALL PASS。

---

## P3（风格/次要健壮性）

1. `src/drivers/serial.c:44-59`：COM3 `serial3_putchar('\n')` 分两次等 THR，第一次成功第二次超时时会留下孤立 `\r`；影响仅是输出美观。
2. `src/lib/stdio.c`：`sprintf` 无界写入调用方 buffer；`int_to_str/int_to_str_padded` 对 `INT_MIN` 的 `-value` 有 UB 风险 ✅（INT_MIN 改无符号取负；sprintf 无界写入为内核内部约定，保留）；内核 `gets` 走 `keyboard_wait_key` 不经过 `sys_keyboard_wait_yield` 的让出路径（仅 kernel shell 使用）。
3. `src/drivers/keyboard.c`：`alt_pressed` 声明后未使用；set1 `apply_modifiers` 对 Caps+Shift 仍输出大写；`keyboard_send_command_with_response` 未使用（编译警告）。✅（已删 alt_pressed/未用函数，Caps+Shift 改为 XOR）
4. `src/shell/shell.c`/`shell_ring3.c`：`split_line` 未闭合引号按字面量处理（与注释一致但仍是边界）；`parse_pid`/PID 解析在 `shell.c` 有溢出保护而 `shell_ring3.c:157-166` 的 `parse_pid` 未做 `pid*10` 溢出检查 ✅（已补上界检查）；`shell_ring3 cmd_bg` 不校验 pid 是否存在/是否真为后台，`bg <bad>` 也打印成功。
5. `src/fs/fat32_name.c`：LFN 只支持 ASCII，非 ASCII UTF-16 会折叠成 `?`，可能造成不同长名映射到同一短名/同一显示名。
6. ~~`src/fs/fat32.c`：`fat32_read_file` 在 buffer 不足时返回成功并把 `*size` 截断为实际复制长度~~ ✅：API 保留（流式调用方依赖"返回实际长度"语义），`cmd_cat` 先 `fat32_stat`，文件大于 64 KiB buffer 时打印 `[cat] truncated: file is N bytes, showing first M` 显式截断提示，不再静默。
7. `src/drivers/vbe.c:125-133`：`vbe_map_framebuffer` 按 `pitch*height` 映射到 `0xE0000000`，无上限/重叠检查；极端模式可能覆盖 `0xE8000000` VT backing 或 `0xF0000000` KMAP。`pitch*height` 也可能 32-bit 回绕。
8. `src/drivers/vt.c`：`vt_fb_stride` 计算失败只打印日志，已 spawn 的 vt 仍会置 `switch_enabled`，F 键请求会被接受但 `vt_do_switch` 因 backing 缺失拒绝，用户只看到 serial 日志。
9. `src/mm/paging.c`：`paging_try_reclaim_page_table` 回收页表后只 `flush_tlb(0)`，未按需刷其它地址；`paging_mm_unmap` 缺 `USER_MM_SPACE_LIMIT` 检查（与 P1-1 相关）。✅（unmap 已补上限检查；reclaim TLB 项保留观察）
10. `src/mm/pmm.c`：`pmm_get_free_frames` 每次 O(位图全扫)（仅 pmm_init 调用，启动一次，可接受）；`g_pmm.used_frames` 维护但未被查询路径使用；高位 `pmm_alloc_page_at_or_above` 只在测试宏路径验证。✅（`pmm_alloc_page_from` 热路径已加 0xFF 字节跳过——见下方测试发现）
11. `src/drivers/acpi.c`：已全量重读。RSDP/FADT/DSDT 定位依赖固件表长度与签名，AML `_S5` 解析是启发式且未做完整 AML 边界校验；reset/shutdown 走多级 fallback，失败最终 `hlt`。固件可信前提下可接受，建议后续加表长度/checksum 复核。
12. `src/drivers/rtc.c`：`rtc_read_time` 未校验 month/day 范围；`rtc_convert_timezone` 对极大 `offset_seconds` 会长循环；`rtc_to_unix_timestamp` 在 RTC 年份 <1970 时结果不可靠。
13. `src/os/panic.c`/`panic_blue_screen`：倒计时会 `sti` 等 PIT；若 panic 发生在 `current_process<0` 且仍有 READY Ring3 进程，IRQ0 理论上可切走显示 panic 的上下文。边界场景，建议 panic 路径关中断 busy-wait 或屏蔽调度。✅（panic_in_progress 置位后 ring3_timer_switch 不再切换）
14. `boot/*.asm`/`gdt/idt`：32-bit protected mode 下 TSS 描述符为 8 字节，DF TSS(0x30) 与普通 TSS(0x28) 不重叠；`regs.h` 与 `interrupt.asm` 栈帧契约有 host 侧测试覆盖。无新增 P0-P2。

> **测试发现（非审计条目）**：为 P3 补 host 测试时抓到真 bug——`src/lib/stdio.c` `int_to_str` 对负数 `str++` 跳过 `'-'` 后 `return p - str` 少算符号位，`sprintf("%d", -42)` 输出 `-4`（INT_MIN 输出 `-214748364`）。`int_to_str_padded` 的 `is_negative` 单独计长不受影响。修复：`negative` 标志补回返回长度（`0ed2c07`）。既有测试无任何负数 `%d` 用例是漏网原因；现已补 -1/-9/-10/-99/-100/INT_MIN+1 边界与 padded 全内容断言。

> **测试发现（QEMU 偶发定位）**：连续 `make test-qemu` 通过率一度跌到 1/5，`-d int` + 分场景复现定位出两个独立原因，均非 R3-N3 回归：① `check_page_faults` 的 stack.elf 断言是**测试竞态**——`STACK-OK` 走 COM3、`[PAGE FAULT]` 走 COM1，两 socket 独立排空，COM1 行可滞后于 COM3 标记；改为 `wait_for_regex` 等待文本（测试健壮性修复）。② oom.elf 排干 PMM 的 malloc 循环**真实超时**——`pmm_alloc_page_from` 逐帧扫 `PMM_MAX_FRAMES`（64GiB 上限 = 16M 帧）位图，实际可用帧仅 ~32K，其余全 1 尾部主导每次分配扫描，碎片化下 oom.elf 的 ~2 万次页分配需数分钟（TCG 下 >240s）。修复：`pmm_alloc_page_from` 遇 `0xFF` 位图字节整段跳过 8 帧（只跳全 1 区，不会跳过空闲帧），OOM 检查恢复 60s 超时后 6/6 连续通过。`pmm_get_free_frames` 仍是 O(全扫)但仅启动调用一次。

> **测试观察（QEMU 偶发，未定性）**：PMM 0xFF 跳过加 `total_frames - frame` 截断保护（`afef7bb`）后首轮 `make test-qemu` 在 `ring3_scenarios` 第二次 `elf` 的 `[SIG] Deliver sig 2` 等待处超时（8s），日志显示第二个 ELF 已 `Scheduling Ring 3` 但 SIGINT 投递未出现；连续 5 次重跑全部 PASS。判定为既有时序 flake（与 PMM 路径无关——`total_frames=16M` 本就是 8 的倍数，clamp 下行为等价），暂不改测试等待逻辑；若再发且失败点集中在 SIGINT 交付，需查 `ring3_signal_scan`/Ctrl+C 投递路径而非加大超时。

---

## 已复核为已修复/不再成立的历史项

以下条目本轮对照当前源码确认状态，不再按未修复重复计入：

- N1 VT framebuffer 与内核堆重叠：已修，`VT_FB_BASE=0xE8000000` 且有 `#error` 约束（`src/drivers/vt.c:17-32`）。✅
- N2 `heap_split` 截断 free list：已修，remainder 走 `heap_insert_free` 有序重插（`src/mm/heap.c:100-118`）。✅
- N3 FAT32 覆盖写先放旧链：已修，`fat32_write_file` 先写新链/更新目录项再释放旧链（`src/fs/fat32.c`）。✅
- `IO_WRITE/IO_READ` 用户指针：已修，`sys_copy_user_string`/`sys_user_buffer_ok` 有界校验（`src/os/syscall.c:291-332,468-499`）。✅
- `user_realloc`/`krealloc` 的“完全无校验”：`kfree/krealloc` 已加范围+magic+pages+free 检查（`src/mm/heap.c:176-195,222-233`），`krealloc` 已补 size 上限（`2d75e54`）；但 `user_realloc` 仍缺入口范围检查，见 P1-2。⬜（部分）
- VT spawn 失败/重试/vt0 回退：已实现 `VT_SPAWN_RETRY`、重试上限、永久失败关 F 键、vt0 回退 ring0 shell（`src/drivers/vt.c`）。✅
- shell3 `cmd_write` 先 unlink 后 open：已修为先 open 再 unlink（`src/shell/shell_ring3.c:807-820`）。✅
- serial TX timeout 仍写：已修，超时丢弃并只告警一次（`src/drivers/serial.c:24-59`）。✅
- `ring3_schedule_mm` mm 双重释放：已修，schedule 接管所有权，失败路径已释放（`src/os/ring3.c`/`src/os/elf.c:129-135`）。✅
- `sys_keyboard_wait_yield` 饿死 `vt_service`：已修，无条件让出到 kernel idle frame（`src/os/syscall.c:56-67`）。✅
- COM1/COM3 职责混用：COM1 诊断/kernel shell，COM3 镜像 `IO_WRITE`，保持分离（`src/drivers/serial.c`/`syscall.c:485-487`）。✅

---

## 建议修复顺序

1. **P1-4 ELF 上限**：把 ELF 段校验收敛到 `USER_MM_SPACE_LIMIT` 并逐页检查 `paging_mm_map`，否则畸形镜像可稳定 panic。
2. **P1-1/P1-2 用户堆**：user heap 元数据按 mm 隔离 + `user_free/user_realloc` 完整范围/pages 校验 + `paging_mm_unmap` 上限检查。
3. ~~**P1-3 `krealloc` size 上限**~~ ✅（`2d75e54`）
4. **P1-5 FAT32/ATA 重入**：为 kernel shell 与 Ring3 并发 FS 加临界区/缓冲隔离。
5. **P2-1/P2-3 syscall buffer 与 demand-map**：明确“已提交页”语义，避免栈页误拒与堆 UAF 被掩盖。
6. ~~**P2-4 页表覆盖**~~ ✅：两函数拒绝覆盖已存在 PTE，`paging_map_page` 拒绝大页 PDE。
7. **P2-5/P2-11 fd/FS 语义**：fd 随进程回收，readdir/report 截断，read/write 偏移语义。**P2-12**：内建长循环命令轮询 `got_sigint` + `cmd_cat` 截断保护（可独立小修）。
8. **P2-6 FAT32 事务顺序**：delete/move 改为“先提交目录项、后释放簇链”。
9. **P2-7/P2-8/P2-9/P2-10**：FAT 分配性能、mm 创建失败原子性、VT backing 泄漏、set2 键盘状态。
10. **P3**：按上表逐项清理；ACPI/RTC 固件解析加固可随后续硬件兼容工作一起做。

---

## 第二轮复审新增条目（mini-libc 首次覆盖 + 关键路径复核）

第二轮重读 `mini-libc/`（第一轮范围外）、复核 `9c557b3`/`2d75e54` 两处修复、并对照 `boot/elf_demo.asm` 与 `build/shell3.elf` 的程序头验证 ELF 装载路径。编号沿用 R2-Nx。

### P2

#### R2-N1 mini-libc `xalloc` 的 `ksize` 32-bit 回绕导致分配不足、后续溢出 ✅

`mini-libc/src/stdlib.c` `xalloc`：`ksize = size + MH_HDR + align + 8` 在 32-bit `size_t` 上回绕。`malloc(0xFFFFFF00)` 之类的巨大 size 会得到一个很小的 `ksize`，内核只分配一页，但头部 `size` 字段记录原始大值；随后 `calloc` 的 `memset(p,0,total)`、`realloc` 的 `memcpy(np, ptr, min(oldsize,size))` 都按大值读写，必然打爆本进程用户堆（自伤，但可稳定复现崩溃）。`calloc` 的 `nmemb*size` 溢出检查拦不住 `calloc(1, huge)` 这条路径。

- 修复：`xalloc` 入口加 `size > UINT32_MAX - (MH_HDR + align + 8)` → ENOMEM；align 上限 `XALLOC_MAX_ALIGN`（1 MiB）同时覆盖 R3-P3#8 的 pow2 归一化死循环。stdlib 测试新增 malloc/calloc/aligned_alloc 巨值用例。

#### R2-N2 `elf_run_vt` 的 -7（mm 耗尽）被当作永久 spawn 失败，瞬时内存压力会永久禁用 vt ✅（-7→RETRY 部分）

`src/kernel.c` `shell3_spawn_on_vt`：只有 `rc == -8`（进程表满）映射为 `VT_SPAWN_RETRY`；`paging_mm_create` 失败时 `elf_run_vt` 返回 -7，被当作 ELF 装载错误 → `vt_latch_spawn_failed` 永久关 F 键。`USER_MM_MAX=8` 的 mm 槽在进程密集/泄漏场景下会耗尽，属于可恢复资源不足，却走了永久失败路径。同函数还有次级问题：`fat32_read_file` 对超 `FAT32_MAX_FILE_SIZE` 的文件截断返回 0（P3-6），`elf_run_vt` 会拿截断镜像解析，大概率 -2 永久 latch。✅ 次级已修：spawn 前先 `fat32_stat`，文件存在但 `is_dir` 或 `size > FAT32_MAX_FILE_SIZE` 时返回 -2 永久 latch（跳过整文件读+ELF 解析）；stat 失败（文件缺失）仍走 RETRY，晚挂载磁盘不受影响。

- 修复：`shell3_spawn_on_vt` 现把 `-7` 与 `-8` 都映射为 `VT_SPAWN_RETRY`（瞬时资源不足重试，不再永久 latch）。次级问题（`fat32_stat` 预检）也已修，见上。

#### R2-N3 `elf32_load` 的段复制依赖 CR0.WP=0，脆弱且未文档化 ⬜

`src/os/elf.c`：按页计算 `PAGE_WRITABLE`（仅 PF_W 段可写），随后切到目标 CR3 以 CPL0 `memcpy` 段内容。对只读 PT_LOAD（`elf_demo.asm` flags=5、`shell3.elf` 的 R-E 段）写入的是无 WRITABLE 的用户页——当前不 panic 只是因为 `boot/boot.asm`/`paging.asm` 只置 PG、CR0.WP=0，supervisor 绕过写保护。一旦将来开启 WP（或在 WP=1 的测试环境），所有含只读段的正常 ELF 都会在装载期触发 "Kernel protection fault" panic。

建议：要么在 `paging_mm_map` 后用 KMAP/物理页写入段数据（不切 CR3），要么显式注释"依赖 WP=0"并加测试；更稳妥是临时把目标页 PTE 置 WRITABLE、拷贝完清除。

### P3

1. `mini-libc/src/stdio.c` `fgets`：`size==1` 时循环不执行，`c` 未初始化却参与 `i==0 && c==EOF` 判断（UB 读栈值）。✅ `c` 初始化为 0，size==1 返回空串不耗输入；stdin 测试新增 `fgets-size1-empty` 断言。
2. `mini-libc/src/ctype.c` `iscntrl`：`c < 32` 漏掉 DEL(127)，`iscntrl(0x7F)` 应为真。
3. `mini-libc/src/time.c` `strftime`：`tm_wday`/`tm_mon` 未校验即索引 `wday_names[8]`/`mon_names[12]`，调用方构造越界 `struct tm` 会造成用户态 OOB 读。
4. `mini-libc/src/stdio.c` `fread` 与 `fs.c` `fs_fread/fs_fwrite`：`size * count` 为 32-bit `size_t`/`unsigned`，大参数回绕后 `total` 偏小，返回值与实际读写不一致。✅ 四处入口加 `count > (size_t)-1 / size` → EINVAL；stdio 测试新增 `fread-overflow` 断言（`fwrite` 同型一并修）。
5. `src/drivers/ata.c`：`ata_read_sectors`/`ata_write_sectors` 发命令前只做 `ata_wait_400ns`（4 次读），不等 BSY 清零；前一次操作未完成时寄存器写入可能被丢弃。建议命令前补 `ata_wait_bsy_clear`。
6. ~~`src/fs/fat32_core.c` `fat32_init`：`g_sector[16] != 2` 拒绝单 FAT 卷；`total_sectors==0` 时不回退读 BPB 19-20 的 16-bit 字段~~ ✅：fat_count 放宽为 1–2；`total_sectors==0` 时回退 `le16(BPB+19)`（扇区单位，与 `fat32_image.py` 一致）。
7. `src/os/ring3.c` `ring3_kill`：对 `current_process` 自身置 DEAD 后不切帧，进程要等到 IRQ0 才被回收（窗口内仍可执行）；`ring3_signal_scan`/`ring3_terminate_current` 路径已处理，仅 kill-self 路径有此小窗口。
8. `mini-libc` `xalloc` 的 malloc 头（base/magic/align/size）位于用户可写内存，用户可伪造头让 `free()` 把任意 `base` 传给 `MEMORY_FREE`；内核 `user_free` 有 magic+范围校验，实际只能命中自己进程堆，记为设计说明而非缺陷。
9. `boot/boot.asm`/`boot/paging.asm`：启用分页时未置 CR0.WP/WP 相关位之外的 CR0 保留位检查；同时 WP=0 使内核可写只读页（含 rodata），属加固建议（见 R2-N3）。

### 复核结论（本轮确认无新问题）

- `krealloc` 上限修复（`2d75e54`）与 grow-merge/shrink 分支的 remainder 处理正确；`heap_split`/`heap_coalesce`/`heap_insert_free` 有序重插无回归。
- `paging_mm_create` 的借出低 4 MiB 复制（bit9 BORROWED）与 `paging_mm_release` 的借出跳过逻辑一致；`mm_ensure_pt` 失败静默 continue 仍是 P2-8。
- `elf32_load` 的 `USER_MM_SPACE_LIMIT` 收敛、逐页 `paging_mm_map`+`get_phys` 校验（`9c557b3`）正确；失败路径由 `elf_run_vt` 统一 `paging_mm_release`，无泄漏。
- `trap.c` isr14 的 demand-map/protection-kill 分支与 `err_code` 位语义核对无误；`isr14_demand_map` 只在 `ring3_current_mm()` 存在时映射。
- `ring3.c` 信号投递（`sig_deliver`/`sig_actionable`/`sigreturn`）、`ring3_foreground_release` 父进程回退、`ring3_schedule_internal` 的镜像/栈范围校验与 mm 所有权转移均与注释一致。
- `syscall.c` 的 `sys_user_buffer_ok`/`sys_copy_user_string` 映射级校验、`sysfs_fread/fwrite` 的 uint64 边界、`FS_READDIR` staging、`PROC_LIST` 12 字节记录与 mini-libc `proc_info_t` 布局一致。
- `fat32_dir.c`/`fat32_name.c`：LFN 序列校验（order/checksum/0xA0 掩码）、`find_free_directory_slots` 的 end-marker 语义、`make_short_alias` 的 `~N` 生成与 `directory_chain_contains` 的 `..` 回溯均正确；P2-6 的 delete/move 顺序问题仍在。
- `mini-libc` `syscall*.S` 的栈参数偏移、`setjmp.S` 的 esp/eip 保存、`crt0.S` 的 argc/argv/envp 帧与内核 ABI 一致；`strtol/strtoul` 溢出、`qsort` 递归深度（迭代大侧）无问题。
- `keyboard.c` set2 断码顺序问题（P2-10）本轮复核属实，默认 set1 不受影响。

---

## 第三轮复审新增条目（syscall.c / mini-libc / syscall ABI 边界）

第三轮重读 `src/os/syscall.c`、`include/os/syscall.h` 与 `mini-libc/` 全部源码（stdlib/stdio/fs/process/signal/time/unistd/console/power/ctype/string/inttypes/assert、全部头文件、`syscall.S`/`setjmp.S`/`crt0.S`），并对照 `src/mm/paging.c`、`src/os/ring3.c`、`src/os/elf.c`、`boot/user.asm`、`linker.ld` 验证页权限与调度契约。编号沿用 R3-Nx。

### P1

#### R3-N1 `sys_user_buffer_ok`/`sys_copy_user_string` 只查 `PAE_PRESENT`，借出低 4 MiB supervisor 恒等映射成为任意物理页读写原语 ✅（`277ca70`）

`src/os/syscall.c:321-357` 的 `sys_user_page_mapped` 调 `paging_mm_get_phys`，后者（`src/mm/paging.c:355-374`）只检查 PTE `PAE_PRESENT` 位，不检查 `PAE_USER`/`PAE_WRITABLE`。而 `paging_mm_create`（`src/mm/paging.c:277-288`）把内核 `pae_low_pt` 的低 4 MiB **supervisor-only 恒等映射**（`src/mm/paging.c:471-475`，无 `PAE_USER`）复制进每个 user_mm 的 VA `0x00000000–0x003FFFFF`。

- 该范围内 VA = 物理地址：PMM 只把 `<1 MiB`、内核镜像与 multiboot 结构标为已用（`src/mm/pmm.c:161-174`），`kernel_end+2 页` 到 4 MiB 的物理页可被 `pmm_alloc_page` 分配给**任意进程的堆/栈/页表/信号页**。用户态碰不到这些页（无 USER 位），但 syscall 校验放行后内核以 supervisor 身份直接 memcpy。
- 写方向：`IO_READ`(sys_gets)、`FS_READ`、`FS_READDIR`、`FS_GETCWD`、`TIME_TO`、`PROC_LIST` 的目标 buffer，以及 `FS_WRITE` 的**源** buffer（内核把物理页内容读出写进文件 → 盘上数据外泄）。
- 读方向：`IO_WRITE` 与所有 `sysfs_resolve_path` 路径参数经 `sys_copy_user_string` 读取 → `IO_WRITE(0x200000)` 把任意物理页内容打印到 VGA+COM3。
- 任一 Ring 3 进程用裸 `int 0x80`（无需 mini-libc）即可触发：`sys_call(SYS_IO, IO_READ, 0x200000, 512)`。

影响：跨进程内存破坏/信息泄漏的确定性原语，且 WP=0 使对只读用户页（ELF text/rodata）的写入也静默成功（应返回 EFAULT 而非写穿）。建议：新增按 access mode 校验的 helper——读要求 `PAE_USER`，写要求 `PAE_USER|PAE_WRITABLE`；`sys_user_buffer_ok` 增加 `writable` 参数，所有 memcpy 目的端传 1、源端传 0；`sys_copy_user_string` 只要求 USER。
- 修复（`277ca70`）：`paging_mm_get_pte` 暴露原始 PTE；`sys_user_page_ok` 要求 `PAE_PRESENT|PAE_USER`（写路径加 `PAE_WRITABLE`），替换原 `sys_user_page_mapped`；`sys_user_buffer_ok` 增加 `writable` 参数。调用点：写方向 `IO_READ`/`sysfs_fread`/`TIME_TO`/`PROC_LIST`/`FS_GETCWD`/`FS_READDIR` 传 1；读方向 `sys_copy_user_string`（IO_WRITE/path）/`sysfs_fwrite` 传 0。QEMU 新增 `bufcheck.elf` 场景验证 0x00100000 读写均返回 -1、合法 buffer 正常。

#### R3-N2 `TIME_SLEEP` 在内核态忙等全程不让出，`sleep()/usleep()` 冻结所有 Ring 3 进程 ✅

`src/os/syscall.c:594-606`：`TIME_SLEEP` 用 TSC deadline + `pause` 在内核态忙等，只在 `pit_ticks()` 变化时做信号检查，没有任何 `ring3_yield_current`。而 `ring3_timer_switch`（`src/os/ring3.c:290-292`）对 `frame->cs` 为内核 CS 的中断帧直接 `return frame`——IRQ0 在 syscall 期间永不调度。

- `sleep(3600)` 使本进程在内核态空转一小时，其它 READY 进程、kernel idle 上下文全部饿死（PIT 仍在走但每次都恢复同一帧）。对比 `IO_READ`/`IO_GETCHAR` 都有 `sys_keyboard_wait_yield` 契约。
- 次级：`sys_gets` 只在 `i==0` 时 yield（为避免重启丢行中字符），行中等键时 `hlt` 同样不让出——用户输到一半走开会让其它进程无限期饿死。

建议：`TIME_SLEEP` 循环里周期性 `ring3_yield_current`（需像 IO_READ 一样回退 eip/返回 klass 重启，或接受 sleep 被信号中断返回）；`sys_gets` 行中等待可考虑把已读字符暂存到内核侧再 yield。

**已修复**：新增 `RING3_PROCESS_SLEEPING` + 每进程 `sleep_deadline`（PIT tick）。Ring 3 的 `TIME_SLEEP` 首次进入时把 deadline 写入并经 `ring3_sleep_yield_current` 挂起（eip 回退 2 + `syscall_switch_frame` + 返回 klass 的重启契约）；IRQ0 的 `ring3_timer_switch` 到期把 SLEEPING 翻回 READY（保留 deadline 让重启的 syscall 自己清零，避免睡眠翻倍）；`ring3_signal_scan` 对有 pending 信号的睡眠者置 READY 并清 deadline（放弃剩余睡眠），`ring3_kill`/`vt_pid_alive`/`PROC_LIST` 均覆盖 SLEEPING；内核态调用方保留 TSC 忙等。新增 `sleep.elf` QEMU 场景验证：睡眠中 F2 在 ~10ms 切换 vt、睡眠正常唤醒、Ctrl+C 可杀死睡眠进程。`sys_gets` 行中等待的次级问题未动。

#### R3-N3 mini-libc `fgets(stdin)`/`fscanf` 尾随空白永远等不到 `'\n'`，正常路径挂起 ✅

内核 `IO_READ`（`sys_gets`，`src/os/syscall.c:112-115`）把 `'\n'`/`'\r'` 吃掉只回显，`in_buf` 里**不含换行符**。mini-libc `in_getch`（`src/stdio.c:243-258`）按行缓冲分发字符：

- `fgets(buf, n, stdin)`（`src/stdio.c:630-640`）以 `c=='\n'` 为行尾——该字符永远不会出现，只能靠 `size-1` 字符耗尽或空行（rc==0→in_getch 返回 -1→EOF）结束。正常用法 `fgets` 读一行会跨行阻塞直到缓冲写满，是确定性挂起。
- `scanf`/`fscanf` 格式串末尾的空白指令（经典 `scanf("%d\n")`）在 `vfscanf` 的 `isspace` 分支 `isrc_skip_ws` 里消费完当前行缓冲后继续 `in_getch` 阻塞等**下一行**——与 hosted scanf 的"等一个换行"语义恰好相反，这里换行已被内核吞掉，等价于必须再输入一整行。
- `getline()`（`src/stdio.c:488-493`）直接走 `IO_READ`，返回值不含 `'\n'`（与 POSIX getline 返回含换行的长度不符），且头文件已声明不可与 getchar 混用——属已知设计，但 `fgets` 无任何注释说明此限制。

建议：`in_getch` 行尾补一个虚拟 `'\n'`（或 EOF 语义改为"行结束"），让 `fgets`/`scanf` 行为与 hosted C 一致；至少在 `fgets`/`stdio.h` 注释中声明 stdin 行为。

**已修复**：① mini-libc `in_getch` 在每次 `IO_READ` 返回 `rc>0` 后向行缓冲追加虚拟 `'\n'`（`in_len = rc + 1`），`fgets`/`scanf`/`fscanf` 由此获得正常行尾语义——连读两行不串行（虚拟换行被上行消费，下次 `in_getch` 触发新 `IO_READ`）；`getchar()` 循环滤掉 `'\n'` 以保持"不返回换行"契约。② 内核 `sys_gets` 的行中挂起状态存在 `struct ring3_process` 的 `gets_buf`/`gets_pos` 字段上（`ring3_gets_take`/`park`/`clear`）：等待按键前无论 `i==0` 与否都先存再 `sys_keyboard_wait_yield`（此前仅空缓冲让出，行中 `hlt` 会饿死 `vt_service`），重启时恢复已读字节数；`release_process_resources` 与 spawn 均清零，kill/复用槽位不会继承悬垂 buf；内核态调用方（`current_process < 0`）三个入口均为 no-op，走原 `hlt` 忙等。测试：mini-libc 新增 `stdio/stdin.elf`（fgets×3 含小缓冲截断 + getchar 过滤断言，runner 注入 5 行输入）；QEMU 新增 `iowait.elf` 场景——IO_READ 行中（已敲 2 字符未回车）按 F2 在 ~10ms 切 vt、补全回车后 LINE-OK。

### P2

#### R3-N4 `fopen(path,"a")` 不追加反而从文件头覆盖；`write(1)`/`read(0)` 不映射到控制台 ✅

- `mini-libc/src/fs.c:72-94` `fs_fopen` 把 `'a'` 与 `'w'` 一样映射为 `FS_O_RDWR`，内核 fd `offset=0`；`fs_fwrite` 按 offset 写 → `"a"` 模式从文件**开头**覆盖写，与 POSIX 追加语义完全相反，属静默数据破坏（`"w"` 不截断已有尾部至少注释承认了，`"a"` 连注释都没有）。内核 ABI 无 lseek/append 模式，无法用现有 syscall 实现真正追加。
- `mini-libc/src/unistd.c:41-47` `read/write` 直接转 `fs_read/fs_write`：`write(1, buf, n)`（STDOUT_FILENO）会查内核全局 `sysfs_fds[1]`——要么返回 -1（fd 未用），要么**写进恰好占用 fd 1 的无关文件**；`read(0,...)` 同理。标准 fd 0/1/2 与内核 fd 表完全不关联，unistd 层 I/O 对控制台不可用。

建议：`fs_fopen` 对 `'a'` 显式返回 ENOSYS/EINVAL 直至内核支持追加或 lseek；`unistd read/write` 对 fd 0/1/2 路由到 `IO_READ`/`IO_WRITE`/`in_getch` 系列，或文档声明不支持。

**已修复**（mini-libc 层，未动内核 fd 表）：① `fs_fopen` 遇 `'a'` 时经新增 `fs_seek_end` 把 fd offset 读到 EOF——ABI 无 lseek，用 `fs_stat` 拿大小后一次性 `fs_read` 穿越（malloc 失败退化为 256B 分块）；语义为"打开时定位到末尾"而非 POSIX 每写追加，已写入 stdio/fs 文档。② `unistd read/write`：`fd==0`（未被文件占用）→ `IO_READ` 整行；`fd==1/2`（未被文件占用）→ `IO_WRITE` 分块输出。关键坑：内核 fd 表全局、从 0 分配且进程退出不回收，真实文件完全可能拿到 fd 0/1/2——曾尝试"烧掉 fd 0-2"方案导致全局表泄漏耗尽，改为 mini-libc 内 fd 追踪表（`fs_owns_fd`，fs_open/fs_close 登记/注销），仅当 fd 0-2 未被本进程打开为文件时才路由控制台。附带确认：`printf`/`fprintf(stdout)` 走独立 `cbuf`→`IO_WRITE` 路径，不经 `write(1)`，本修复只影响直接调 `read`/`write` 的程序。测试：`stdio/stdio` 加 append 读回断言（abc+w→a 写 def→读回 abcdef）；`os/unistd` 加 `write(1)/write(2)` 返回值断言 + runner 校验 COM3 出现 `W1-OK`/`W2-OK`；`stdio/stdin` 末尾加 `read(0)` 整行断言（runner 注入第 6 行 `fd-read-line`）。mini-libc 套件 19/19。

#### R3-N5 `execve` 成功后调用进程不退出，新旧进程并存 ⬜

`PROC_EXEC`（`src/os/syscall.c:682-695`）调 `elf_run` 只 `ring3_schedule_mm` 一个**新**前台进程，随后返回 0；调用者 syscall 正常返回 → mini-libc `execve` 返回 0，原进程继续运行。`mini-libc/include/unistd.h:26` 注释声称"Returns only if the exec fails"，与实际不符。POSIX exec 语义是镜像替换；当前实现是"再 spawn 一个前台进程"，且旧进程仍占一个进程槽/CR3。

建议：要么 `PROC_EXEC` 成功路径对当前进程 `ring3_terminate_current`（真 exec），要么修正 unistd.h 注释把它定义为 spawn-and-continue。

#### R3-N6 `user_entry` 演示代码页被映射为 `WRITABLE|USER|BORROWED` 且所有 mm 共享同一物理页 ✅（去 WRITABLE 部分）

`src/os/syscall.c`（`PROC_RUN_USERCODE`）与 `src/shell/shell.c`（`cmd_ring3`）都把 `(uint32_t)user_entry` 处的物理页以 `PAGE_PRESENT|PAGE_USER|PAGE_BORROWED` 映射进新 mm（`PAGE_WRITABLE` 已移除）。`linker.ld:28-33` 的 `.user.text` 位于低半区恒等映射内，`physical=vaddr=user_entry`，**每个进程映射的是同一物理页**。

- ~~任一 Ring 3 进程向自己的 `user_entry` VA 写入即可改写共享代码页~~ → 用户态写该页现在触发保护错误杀进程；内核恒等映射仍可写（WP=0 下 supervisor 本就可写），彻底隔离需每次 spawn 私有物理页拷贝。
- `user_prefix` 字符串同页只读使用（`lodsb`），不受影响。

#### R3-N7 `fprintf`/`fwrite` 到 REG 文件逐字符 `FS_WRITE`，每次内核整文件 read-modify-write ⬜

`mini-libc/src/stdio.c:522-537` `file_putc_raw` 对 `FS_FILE_REG` 每字符调 `fs_fwrite(&ch,1,1,f)` → `SYS_FS/FS_WRITE` → `sysfs_fwrite` 每次 `fat32_read_file` 整文件 + `fat32_write_file` 整文件回写（`src/os/syscall.c:447-479`）。`fprintf(f, "...")` 输出 N 字符 = N 次全文件 IO，复杂度 O(文件大小×N)；`fputs`/`fputc` 同理。叠加内核 P2-5/P2-11 的全局 fd/整文件语义，向文件写几 KB 即不可用。`fgets`/`fgetc` 反向同样每字节整文件重读。

建议：mini-libc FILE 层加写缓冲（攒批后一次 `fs_write`），读侧加预读缓冲；根治仍需内核流式 FS（见 P2-5）。

#### R3-N8 `vformat`/`vfscanf` 忽略 `ll`/`hh` 长度修饰，`%lld` 参数错位 ⬜

`mini-libc/src/stdio.c:145-146`（输出）与 `:381`（输入）把 `h/hh/l/ll/j/z/t/L` 全部跳过按 `int`/`unsigned` 处理。i386 上 `long long` 占两个栈槽：`printf("%lld %d", ll, x)` 中 `va_arg(ap,int)` 只取低 4 字节且 ap 只前进 4 字节，**后续所有参数整体错位**；`scanf("%lld", &ll)` 只写低 4 字节，高 4 字节残留。`inttypes.h` 注释承认"%lld is not yet parsed"，但 PRId64 宏仍展开为 `"lld"`，用户按标准用法必然踩坑。

建议：解析 `ll`/`l` 并对 64 位参数用 `va_arg(ap, long long)`/`unsigned long long`（需要 out_uint_x 支持 64 位除法——可用 `__udivdi3` 或手写）；或从 inttypes.h 移除 64 位 PRIm 宏直到实现。

### P3

1. ~~`src/os/syscall.c` 各 `SYS_*` 已知 class 的 `default:` 子操作分支一律 `return 0`——拼错 op 号静默"成功"~~ ✅：六处子操作 default 统一改为 `return (uint32_t)-1`，与未知 class 一致；已 grep 确认无调用方依赖"未知 op 返回 0"。中英 `04-syscall-abi.md` 返回值约定与错误语义小节已同步。
2. `mini-libc/src/stdlib.c:204` `strtol` 在 `acc=2^31`（`LONG_MIN` 边界）时 `-(long)acc` 构成 `-(LONG_MIN)` UB（x86 上碰巧正确）；`abs(INT_MIN)`/`labs(LONG_MIN)` 同型 UB。
3. ~~`mini-libc/src/stdio.c` `snprintf(NULL, 0, ...)` 因 `buf==0` 走 console 分支把内容打印到屏幕~~ ✅：`buf==NULL || n==0` 改走 1 字节 cap 的丢弃 sink 只计数；顺带修复 `snprintf(buf, 0, ...)` 原先 cap=0 无界写 buf 的溢出。stdio 测试新增 `snprintf-null0-count`/`snprintf-size0-nostore`/`snprintf-size1`。
4. ~~`mini-libc/src/stdio.c` `vfscanf` 的 `eof_hit` 只在**字面量**分支设置~~ ✅：`in_src` 新增 `eof` 标志由 `isrc_getc` 统一置位；`assigned==0 && matched==0 && eof` → 返回 EOF，覆盖 `%s`/`%d`/`%c` 首字符即 EOF 的路径；匹配失败（非 EOF）仍返回 0。stdio 测试新增 `sscanf-empty-eof`/`sscanf-ws-eof`/`sscanf-mismatch-not-eof`。
5. `mini-libc/src/stdio.c:255` `in_getch` 把空行（内核 rc==0）当 EOF 返回 -1：`getchar()` 在用户按一次回车时返回 EOF，是瞬时错误而非流终止。
6. `mini-libc/src/stdlib.c:21-25` `_Exit`/`exit` 恒以 `ecx=0` 调 `PROC_EXIT`，`status` 被丢弃（内核本就不记录，但 ABI 注释"ecx: 退出码"有误导）；`signal()`/`kill()` 的早退分支不设 `errno`。
7. `mini-libc/include/stdint.h`：`intmax_t`/`uintmax_t` 定义为 `int`/`unsigned int`（hosted LP32 通常为 `long long`）；`int_least8_t` 等 least 类型取 `int` 过宽但合法。`inttypes.c` 的 imax\* 与之自洽，仅与 hosted C ABI 有偏差。
8. `mini-libc/src/stdlib.c` `xalloc` 的 align 归一化 `while (a < align) a <<= 1`：用户伪造 malloc header 的 `align` 字段为非 2 幂大值（如 `0x80000001`）会让 `a` 溢出为 0 后死循环——仅自伤（header 在自己地址空间），但 `hdr_of` 不校验 align 幂次/上界。✅ `xalloc` 入口 `align > XALLOC_MAX_ALIGN`（1 MiB）→ ENOMEM，伪造 header 的 align 同样被 `realloc`→`xalloc` 路径拦截；`a <<= 1` 不再可能溢出。
9. `src/os/syscall.c:855-867` `sys_call` 是内核态 `int 0x80` 包装：`current_process < 0`（内核/idle 上下文）时 `PROC_EXIT`/`PROC_YIELD` 等静默无效或走默认分支，属未文档化的边界。
10. ~~`src/os/syscall.c` `sysfs_fd.size` 字段在 `FS_READ`/`FS_WRITE` 中被维护但从不参与任何判定（死字段）~~ ✅：字段及三处写入已删除；`FS_OPEN` 的 mode 校验（`mode > SYSFS_O_RDWR` 拒绝）本就正确。
11. `ps` 把 SLEEPING 进程显示为 `UNUSED` ✅（用户实测反馈）：`src/shell/shell_ring3.c` `state_name` 与 `src/shell/shell.c` `cmd_ps` 的状态映射都缺 `PROC_ST_SLEEPING`/`RING3_PROCESS_SLEEPING` 分支，落到 default/"UNUSED"。表现：snake.elf 运行中（绝大部分时间在 `TIME_SLEEP`）`ps` 显示 `pid=3/4 UNUSED`，但进程存活且 `kill` 正常（`ring3_kill` 已覆盖 SLEEPING）。附带观察：`ring3_process_list` 返回全部 4 个槽位（含 pid=0 空槽），ring3 shell 的 `ps` 会多打 `0 UNUSED` 行；内核 shell `cmd_ps` 跳过 pid==0 不受影响。已修：两处状态映射补 `SLEEPING` 字符串。
12. VBE 光标残影/串扰（用户实测反馈）：snake.elf 运行中切到 VT1 后，①光标"一直在串"——光标是画进像素 framebuffer 的（`src/drivers/vbe.c` `vbe_draw_cursor` 画 cell 底部 2 行前景色像素），`vbe_scroll_up` 按像素行拷贝会把光标条当内容滚走留下永久残影；非活动 vt 的 backing store 里也烧着光标像素，`vbe_console_switched` 切回再画一个新的而旧残影不清除，光标条越积越多。②字符"会串"——`vbe_erase_cursor` 用**背景色**填充光标 cell 底部 2 行而非恢复原字符：光标落在已有字符的 cell 上（滚屏后、`\b`、VT 切回恢复光标位置）时字符下两行被抹掉显示残缺；且屏幕是纯像素缓冲没有字符 cell 层，无法区分"光标覆盖区"与"字符像素"，写字符/滚屏/切 vt 都可能留下光标条或吃掉字符笔画。修法方向：引入字符 cell 缓冲层（cell→glyph+颜色，光标只作渲染态），或滚屏/切 vt 时先整屏重绘文本再画光标。范围说明（用户确认）：snake 整屏重绘在 VGA/VBE 上都会闪烁，但 VGA 文本模式 cell 写入便宜、闪烁不明显；VBE 每 cell 一次字模 blit，重绘慢且可见闪烁。光标残影/串扰与 VT 切换问题仅 VBE 有。
13. `vbe_putchar` 的 `\b` 处理只向左一步并用空格 glyph 覆盖（`src/drivers/vbe.c:380-385`），不擦除 cell 内残余像素之外的内容、也不触发 `vbe_scroll_up` 的行逻辑；连续 `\b` 跨行/跨屏边界行为未定义（停在 col 0 不回退到上一行末尾）。
14. ~~`acpi_shutdown` 串口输出截断~~ ✅：新增 `serial_flush()`（等 COM1 LSR TEMT，THR+FIFO+移位寄存器全空，带超时上限）；S5 内存/IO 写入前、每个备用端口（0xB004/0x604/0x4004/0xCF9）写入前均先打印 `powering off via ...` 标记并 `serial_flush()`，"all shutdown methods failed, halting" 后也 flush。断电瞬间不再有排队中的诊断尾巴被腰斩。
15. 串口双端口形态不一致：`serial_init`（`src/drivers/serial.c:4-20`）同时初始化 COM1(0x3F8) 与 COM3(0x3E8)，但 Makefile 的 QEMU 命令行只挂 `-serial stdio`（COM1→stdio）；COM3 输出（`serial3_print`，如 `SYS_POWEROFF` 路径 `src/os/syscall.c:539`）在日常 `make run` 下没有接收端，QEMU 里写 COM3 只是空发。`serial3_tx_timeout_warned` 的超时告警也走 COM1，会与正常日志交错。

### 复核结论（本轮确认无新问题）

- `syscall.S` 四个 wrapper 的栈参数偏移（+20/+24/+28/+32/+36）、callee-saved 保存顺序与 `int 0x80` ABI 一致；`sys_call`（内核侧 inline asm）与 mini-libc 路径共用同一 `CD 80` 编码，`sys_keyboard_wait_yield` 的 `eip -= 2` 回退对两条路径都成立。
- `sys_gets`/`IO_GETCHAR` 的 yield-restart 契约（返回 `klass` 使 eax 槽重派发原 class+op）、fatal abort 后跳过用户 buf 写入、`i==0` 才 yield 的行中字符保护均与注释一致；P0-1/P0-2 修复无回归。
- `sysfs_fopen/fread/fwrite` 的路径解析、`is_dir`/exists 组合判断、`(uint64_t)offset+size` 上界、`sysfs_fd_index` 边界均正确；`fat32_list_directory(path, 0)` 的 NULL callback 有 `callback != 0` 保护（`src/fs/fat32_dir.c:304`），`FS_CHDIR` 探测安全。
- `ring3_signal_set_handler` 的 `handler > SIG_IGN && handler >= USER_SPACE_END` 边界、`sig_actionable` 的 IGN/DFL 分类、`sig_deliver` 的 CR3 切换写帧、`sigreturn` 的整帧恢复与 mini-libc `signal()` 的 userspace handlers 缓存语义一致；`SIG_IGN=1`/`SIG_DFL=0` 两端取值吻合。
- `crt0.S` 的 argc/argv/envp 帧、`setjmp.S` 的 esp+4/eip 保存与 longjmp 恢复、`qsort` 的小侧递归、`strtol/strtoul` 的 ERANGE/前缀检测、`bsearch`/`memmove` 重叠方向均正确。
- `PROC_LIST` 12 字节记录与 `proc_info_t` 布局、`FS_*` 参数序（a1=path/fd, a2=buf, a3=size）与 `include/os/syscall.h` 及 mini-libc `sys/syscall.h` 两份头文件逐一核对一致。

---

## 第四轮复审新增条目（VGA CRTC 滚动环 / 光标显隐 / MBR 引导器 / mini-libc rand / 示例程序）

第四轮覆盖 `4b54769..HEAD`（`8ff7dca`）全部变更，并首次全量审计 `boot/bootloader.asm`（两级 MBR 引导器在前两轮基线 `b1989bf`/`9dee583` 时尚不存在，属审计盲区）。编号沿用 R4-Nx。

### P0

#### R4-N1 VGA 文本模式切走 vt 后 `scroll_row` 残留，非活动 vt 的 putchar 按陈旧偏移越界写 `text_cells`，确定性破坏内核 BSS ✅已修

`src/drivers/vga.c` 新增的 CRTC 硬件滚动环（200 行 / 16000 cells）让**活动** vt 的 `vga_ctx.scroll_row` 随滚动增长（0–175）。`vt_do_switch`（`src/drivers/vt.c:240-253`）切换时只保存/恢复可见 25 行、并对**新进入**的 vt 调 `vga_text_reset_scroll(target)`——**旧 vt 的 `scroll_row` 不复位**。

- 非活动 vt 的 `vga_target` 是其私有 `vts[vt].text_cells`（仅 2000 cells = 25 行）；但 `vga_putchar`（`vga.c:242-250`）的普通字符/退格路径一律用 `(ctx->scroll_row + ctx->cursor_row) * 80 + col` 索引。软件滚动分支（`vga.c:122-141`）不用 `scroll_row`，所以 `\n`/滚动本身不炸——**第一个可打印字符就炸**：`scroll_row=100` 时 index ∈ [8000, ~10000]，相对 `text_cells` 起点字节偏移 16–20 KB，越过 `struct vt_state`（约 4 KB）写进 `vts[1]`、`fb` 指针及更远的 BSS 全局。
- 触发路径完全正常可达：文本模式下内核启动日志必然滚动 vt0 的环（`scroll_row>0` 几乎必然）；按 F2 切到 vt1 后，vt0 上仍在运行的进程继续输出即触发——最直接的是 vt0 上运行中的 snake.elf（`TIME_SLEEP` 让出后每 120 ms `build_frame`→`IO_WRITE`→`vga_putchar`，切走后照样跑），或 vt0 shell3 的任何后续输出、内核态 `vga_print_*`（`vt_render_index()` 回退 VT_FALLBACK=0）。
- `vga_clear` 的非活动分支、`vga_get/set_cursor` 均不复位 `scroll_row`；`vga_text_reset_scroll` 全库仅 `vt_do_switch` 对 target 调用一次。

建议：`vt_do_switch` 在 `vt_active = target` 之后对 old 也调 `vga_text_reset_scroll(old)`（此时 old≠active，只清字段不写 CRTC）；更稳妥是 `vga_putchar`/`vga_update_cursor` 仅在 `vt == vt_active_index()` 时使用 `scroll_row`，非活动路径强制按 0 计。QEMU 文本模式（`-kernel` 无 VBE）下：vt0 刷屏→F2→vt0 跑 snake，预期内核 panic/BSS 损坏。

**修复（已落地）**：采用方案 A——`vt_do_switch` 在 `vt_active = target` 之后追加 `vga_text_reset_scroll(old)`（`vt.c:255`）。此时 `old != vt_active_index()`，`vga_text_reset_scroll` 只清 `scroll_row` 字段、不写 CRTC（`vga.c:426-432` 已核对该分支）。此后非活动 vt 的 `scroll_row` 恒为 0，putchar 索引上限 `(0+24)*80+79=1999` 严格落在 2000-cell `text_cells` 内。`make test` 47/47、`make test-qemu` ALL PASS。

### P1

#### R4-N2 `bootloader.asm` stage2 内核大小上限 16384 扇区（8 MiB）超过实际 raw 区 14336 扇区（约 7 MiB），超限内核静默覆写 FAT32 分区 ✅已修

`boot/bootloader.asm:358` `cmp ebx, 16384; ja .ksize_big` 允许最多 8 MiB 内核；但 superdisk 布局把 FAT32 分区起始于 LBA16384，内核 raw 区实际只有 LBA2048–16383 = **14336 扇区 ≈ 7.0 MiB**。`kernel_size` 一旦超过该值，stage2 的 EDD 读+`rep movsb` 会把内核尾部写进分区前部（dd 写入顺序：bootloader→kernel@2048→disk@16384，kernel 超长时 `dd if=$(KERNEL_RAW) seek=2048` 本身就已经覆写了分区内容——Makefile 同样无任何尺寸校验）。当前 `build/myos.raw` = 5,763,072 B（约 5.5 MiB），余量仅 ~1.5 MiB，内核增长即可踩中，且是**静默文件系统损坏**而非启动失败。

建议：stage2 上限改为 `14336`（或按 `SUPERDISK_PART_LBA-2048` 常量）；Makefile `$(SUPERDISK)`/`$(BOOT_IMG)` 加 `KERNEL_RAW` 大小断言（>7 MiB 直接报错）。

**修复（已落地）**：两处都改——`bootloader.asm` stage2 上限 `16384`→`14336` 扇区（= LBA2048–16383，msg_kbig 文案同步改 "~7 MiB"）；Makefile `$(BOOT_IMG)` 加断言（raw ≤ `(32768-2048)*512` = 15 MiB，boot.img 无分区时的实际上限）与 `$(SUPERDISK)` 加断言（raw ≤ `(SUPERDISK_PART_LBA-2048)*512` = 7 MiB，超限直接 `exit 1` 报错而非静默覆写分区）。QEMU 实测 superdisk 冷启动：`kernel bytes: 5763072 -> sectors: 11256` < 14336 ✓，FAT32 挂载 LBA16384、双 vt shell3 正常。

### P2

#### R4-N3 Multiboot `mem_upper` 硬编码 `0x10000`（64 MiB），与实际内存无关 ⬜

`boot/bootloader.asm:308` `mov dword [0xA008], 0x10000`——mem_upper 单位是 KB，即恒报 64 MiB。正常路径 `pmm_walk_mmap`（`src/mm/pmm.c:85-114`）走 E820 图不受影响；但一旦 E820 缺失/`found=0` 回退（`pmm.c:144-158`），PMM 会按 64 MiB 标记可用内存：`-m 32M` 之类的小内存配置会把不存在的物理页标为 free → 分配后访问 fault；大内存机则浪费 >64 MiB。另 `flags=0x41`（mem+mmap）本身正确，mmap_length/addr（0x2C/0x30）与 `pmm.c` 的 `MULTIBOOT_INFO_*_INDEX` 逐一核对无误。

建议：mem_upper 由 E820 末尾可用区推导（`min(上界, 实际 RAM)`），或至少在注释/文档声明"仅 fallback、假定 ≥64 MiB"。

#### R4-N4 snake 满板时 `place_food` 死循环，`over` 永远置不上 ✅已修

`mini-libc/examples/snake.c`：`step()` 在 `eating && len >= MAXLEN` 时置 `over` 返回，但**吃下最后一格食物使 `len` 达到 `MAXLEN`（200=满板）的那一步**会先 `++len` 再 `place_food()`——此时棋盘无空格，`place_food` 的 `for(;;)` 永远找不到 `!on` 的位置，在 `step()` 内部死循环，`over` 无机会置位，游戏卡死（只能 Ctrl+C）。`len==MAXLEN` 检查应放在 `++len`/`place_food` 之前按"吃后是否满板"判断。

建议：`if (eating) { if (len + 1 >= MAXLEN) { over = 1; return; } ++len; ... place_food(); }`——满板即通关，不再放食物。

**修复（已落地）**：`step()` 中 `eating && len >= MAXLEN` 改为 `len + 1 >= MAXLEN`，在 `++len`/`place_food` 之前判满板置 `over`，`place_food` 不再死循环。

### P3

1. `boot/bootloader.asm` 首次审计的次要项：① stage1 CHS 读 LBA1-3（C0/H0/S2-4）假定每磁道 ≥4 扇区——HDD MBR 场景几何恒为 63 spt，可接受；② 全程无 `int13 AH=00h` 复位，SeaBIOS 容忍；③ `ser_putc` 等待无超时（无 COM1 时端口读回 0xFF，THR 空位恒真，不会挂）；④ E820 循环用 `bp` 做计数器，依赖 BIOS 保留 BP（常规做法，但 ebx 才是规范延续寄存器）。⑤ stage2 的 `mem_upper`/`flags` 之外字段（boot_device/cmdline/mods）未清零，内核不读故无影响。
2. 内核 `.bss` 无任何路径显式清零（`boot.asm`/`bootloader.asm`/`kmain` 均无 bss memset，也无 `_end` 符号）：当前依赖 QEMU/固件上电即零 RAM。MBR 路径在真实硬件热重启或复用脏内存的场景下 bss 会带垃圾（全局状态/页表保留区都在 bss）。历史遗留、与引导方式无关，建议后续在 `start`/`kmain` 早期按 linker 符号区间清零。
3. `IO_CURSOR_HIDE/SHOW`（`syscall.c:649-654`）按 vt 记录 `cursor_enabled`，但**进程死亡不复位**：snake/tetris 用 SIGINT handler 恢复，SIGKILL/默认处置或崩溃后该 vt 光标永久隐藏（VGA CRTC bit5 / VBE 不再绘制），shell3 spawn 也不重置。UX 级残留。
4. `vga.c:101-118` 环形回绕拷贝与 frontier 清行把 `volatile uint16_t*` 强转为 `uint16_t*`，丢失 volatile（语义无碍，风格）。`vga_text_visible_offset`/`reset_scroll` 的 `vt` 参数已做边界钳制 ✓。
5. `mini-libc/src/stdlib.c` rand：`hw_rand` 的 `rdrand` retry 循环在 CF=0 时无限重试（RDRAND 未就绪理论上可长等，实际 CF=0 仅当 DRBG 未初始化）；`cpu_has_rdseed` 的 leaf7 存在性判断正确（先查 max leaf≥7 再读 EBX.18）。`srand` 后硬件路径永久关闭，与注释一致。
6. `Makefile` `$(KERNEL_RAW)` 用 `kernel_end` VMA 减 `0xC0000000` truncate——已核对与 objcopy binary 布局一致（file offset = VMA−KERNEL_VIRT_BASE，LMA=offset+1MiB），无 off-by-1MiB；`$(BOOT_IMG)` 16 MiB 填充对当前 5.5 MiB 内核足够。
7. `test/python/test_storage_shell_contracts.py` 同步 `disk:` 依赖串 `shell3 examples` ✓；`docs/` 双语已随功能同步，无漂移。

### 复核结论（本轮确认无新问题）

- **bootloader.asm 逐项核对**：stage1 CS 归一化 far jump、DL 盘号保存（0x510）、A20 端口 0x92 + 0xFFFF0:0x10 别名检测、CHS 读 3 扇区到 0x7E00、`%if ($-$$)>446` 分区表断言均正确；stage2 E820→Multiboot mmap 转换（size=20 语义与 `pmm.c` 的 `entry_size+4` 步进一致，type 1=usable）、info 块 0xA000 布局与 `pmm.c` 索引（flags@0/mem_upper@8/mmap_length@0x2C/mmap_addr@0x30）、EDD DAP@0x500/bounce@0x10000/LBA@0x508、`a32 rep movsb` flat-real-mode 拷贝、GDT（null/code 0x08/data 0x10，limit 23）与 `lgdt` 24-bit 伪描述符、`jmp START_ADDR=0x101000`（=nm `start`）→ `boot.asm` 的 `push ebx`/`call kmain` 栈参数传递链、`kernel_size` patch 点文件 offset 2044=物理 0x83FC 全部一致。`pm_entry` 只开 PE 不开 PG，由 `boot.asm` 自建 PAE 页表，衔接正确。
- **VGA 滚动环机制本身**（除 R4-N1）：frontier 先清后露、回绕时整窗拷回顶部、start address 高低字节序（0x0C=high/0x0D=low）、光标位置 `scroll_row+cursor_row`、`vt_do_switch` 的 vis_off+2000≤16000 边界均正确；陈旧行不会进入视野（每行入窗前必清）。
- **VBE/文本光标显隐**：`cursor_enabled`/`cursor_visible` 状态机、hide 先 erase 后冻结、`vbe_cursor_tick` 只对活动 vt、`vga_console_switched` 补写光标形状寄存器均一致；`IO_CURSOR_HIDE/SHOW` syscall 分发正确。
- **mini-libc rand**：CPUID leaf0/leaf7 判定、RDRAND/RDSEED `setc` 取 CF、RDSEED 1024 次重试→TSC/PID 兜底、`srand` 强制确定性路径均正确。
- **snake 差异重绘**：`frame`/`prev` 双缓冲 diff、墙只画视觉边界（逻辑仍 wrap）、`memmove` 长度 `(eating?len:len-1)` 不越 MAXLEN、撞尾 `lim` 排除将让出的尾节、SIGINT handler 恢复光标均正确（满板死循环见 R4-N4）。
- **Makefile**：`examples` 目标依赖 `libmyc`、ELF 链接 `-nostdlib -static -no-pie -Wl,-e,_start` 与 shell3 一致；`superdisk` 分区表项（0x80/0x0C/LBA16384）与 `run-superdisk` QEMU 参数正确（内核尺寸上限问题见 R4-N2）。

---

## 第五轮复审新增条目（syscall/ELF/FAT32/VBE/ACPI/mini-libc 内存与 PRNG 深入复核）

第五轮基线仍为 `8ff7dca`（HEAD 未变），覆盖前几轮未逐行审计的路径：`src/os/syscall.c` 全量（user heap、sysfs fd、yield-restart）、`src/os/elf.c`、`src/fs/fat32*.c` 全量、`src/drivers/vbe.c`/`acpi.c`/`rtc.c`/`pit.c`/`pic.c`/`tsc.c`、`boot/interrupt.asm`/`boot.asm`/`boot/paging.asm` 帧布局、`mini-libc/src/{stdlib,fs,stdio,signal,process,time,console,power}.c` 与 `syscall.S`/`crt0.S` ABI。编号沿用 R5-Nx。

### P1

#### R5-N1 ring3 shell 的 `rm -f`/`rmdir -f` 可对 `.`、`..` 及 cwd 祖先递归清空，无任何保护 ✅已修

`src/shell/shell_ring3.c:882-954`：`cmd_rm -f`/`cmd_rmdir -f` 直接调 `rm_recursive(path,0)`（531-550 行），后者对目录先 `read_dirents` 逐子项递归删除、最后 `fs_rmdir(path)`。**没有任何等价于内核 shell `disk_path_contains_current`（`src/shell/shell.c:791-822`，`cmd_rmdir` 用它拒绝删除 cwd/祖先）的检查**——内核 shell 只允许删空目录且有祖先保护，ring3 shell 连这层都没有。

- `rm -f .`：`fs_stat(".")==-2` → `rm_recursive(".")` → 删光 cwd 全部内容后 `fs_rmdir(".")` 把 cwd 目录本身删掉；`g_cwd`（`fat32.c:299`）仍指向已删除路径，此后所有相对路径 `resolve_directory` 失败，shell 文件操作全部失效（只能 `cd /` 恢复）。
- `rm -f ..`（或 `rmdir -f /` 的变体路径）：对**父目录**递归，等于清空 cwd 上级整棵子树——一次命令即可毁掉盘上大部分数据。
- `fs_rmdir(".")`/`fs_rmdir("..")` 非递归路径同样可达：`rmdir .` 在 cwd 非空时失败，但 `rmdir` 空目录场景下 `rmdir .`/`rmdir ..` 会删掉 cwd/父目录入口本身。

建议：ring3 shell 增加与 `disk_path_contains_current` 等价的检查（解析目标绝对路径后，若其是 cwd 或 cwd 的祖先则拒绝），`rm_recursive`/`cmd_rmdir`/`cmd_rm` 三处入口统一拦截；或在 syscall 层 `FS_RMDIR`/`FS_UNLINK` 拒绝目标等于/包含 `g_cwd` 的路径（注意 `g_cwd` 是全局的，多 vt 共享 cwd——按进程保护更合理，但最小修复是 shell 层）。

**修复（已落地）**：采用 shell 层方案——`shell_ring3.c` 新增 `path_absolute()`（用户态实现 `fat32_resolve_path` 等价语义：相对路径拼 cwd、折叠 `//`、解析 `.`/`..`）+ `path_is_cwd_or_ancestor()`（规范化绝对路径与 `fs_getcwd` 结果做 '/' 边界前缀比较，`/` 特判为全包含）+ `rm_check_target()` 统一拦截；`cmd_rm`/`cmd_rmdir` 在参数解析后、`fs_stat`/`rm_recursive`/`fs_rmdir` 前调用，force 与非 force 路径全覆盖（含 `rmdir .`/`rmdir ..` 非递归情形）。QEMU 实测 19 项检查全过：`rm -f .`/`..`/`/`、`rmdir .`/`-f /`、cwd 内 `rm -f ..` 与 `rm -f <cwd>`、`rm -f ../..` 均被拒绝且父目录完好；cwd 内删文件、父目录 `rmdir` 空目录、`rm -f` 递归删树、`rm` 普通文件全部正常。`make test` 47/47。

### P2

#### R5-N2 `user_alloc`/`user_realloc` 不检查 `mm==0`，内核态 `sys_call(SYS_MEMORY,…)` 必然空指针 panic ✅已修

`src/os/syscall.c:212-360`：`user_alloc` 首行 `user_find_free(mm, pages)` 直接解引用 `mm->user_free_list`（223 行）；`user_realloc` 同样经 `user_alloc`/`user_free`。`user_free`（271-274）显式判了 `mm == 0` 直接返回，alloc/realloc 没有——同一文件内防御不一致。

- `SYS_MEMORY` 分支（735-758）用 `ring3_current_mm()` 取 mm，内核上下文（`current_process == -1`，如 supervisor shell、`sys_call` 内核侧辅助函数 `sys_malloc/sys_calloc/sys_realloc/sys_free`，syscall.c:996-1010）下返回 0 → `user_alloc(0, size)` → `mm->user_free_list` 读空指针 → #PF → `isr14` 判为非法内核页错误 panic。
- 当前不可达：`sys_malloc` 等辅助函数在内核中无调用者（grep 仅定义处），ring3 进程必有 mm——属**潜伏**缺陷，但 `sys_call` 本身就是内核可调用的公开入口，任何未来 supervisor 用法都会踩中。

**修复（已落地）**：`user_alloc`/`user_realloc` 入口各加 `if (mm == 0) return 0;`，与 `user_free` 防御对齐，内核态 `sys_call(SYS_MEMORY,…)` 返回 0 而非 panic。

建议：`user_alloc`/`user_realloc` 入口加 `if (mm == 0) return 0;`（与 `user_free` 对齐），或 `SYS_MEMORY` 分支对 `mm==0` 直接返回 -1。

#### R5-N3 `fat32_copy_file` 对 >1 MiB 文件静默截断，`cp` 报成功但内容不全 ⬜

`src/fs/fat32.c:134-143`：`cp` 先 `kmalloc(FAT32_MAX_FILE_SIZE)`（1 MiB）再 `fat32_read_file(src, buf, 1MiB, &size)`。`fat32_read_file`（fat32.c:38-50）在 `file_size > buffer_size` 时把 `to_read` 截到 buffer_size、读满后 `offset == buffer_size` → **返回 0（成功）**，`size` 只反映实际读到的字节。`fat32_copy_file` 随后 `fat32_write_file(dst, buffer, size)` 写入截断内容并返回 0——上层 `cp`/`copy` 命令报成功，目标文件是残缺副本，无任何截断提示。

建议：`fat32_copy_file` 用 `fat32_stat` 先取真实大小，> `FAT32_MAX_FILE_SIZE` 时显式失败（或分块流式拷贝）；至少在返回值/打印中区分"完整拷贝"与"截断拷贝"。

#### R5-N4 `find_entry_by_name`：带 LFN 的条目只按长文件名匹配，8.3 别名永远查不到 ⬜

`src/fs/fat32_dir.c:62-83`：`matched = has_long_name ? strcmp(name, long_name)==0 : (has_short_name && memcmp(entry, short_name,11)==0)`。`lfn_decode` 成功（checksum 匹配）时**只走 strcmp 长名分支**，短名 memcmp 被短路。

- 后果一（明确缺陷）：带 LFN 的文件无法用其 8.3 别名访问——`VeryLongName.txt` 生成别名 `VERYLON~1.TXT`，`cat VERYLON~1.TXT`/`cp`/`mv` 全部 not found（`has_long_name=1` 时 `has_short_name` 的 memcmp 根本不执行）。Windows 侧按别名可访问，双向不一致。
- 后果二（设计使然，记录备查）：LFN `strcmp` 大小写敏感是契约测试 `test_fat32_lfn_names_preserve_case_and_match_exactly` 明确断言的行为；但与 8.3 匹配（`name_to_83` 统一大写、天然不敏感）混用时，同目录内 `foo.txt` 能 `cat FOO.TXT`、`Foo Bar.txt` 不能 `cat foo bar.txt`，用户可感知不一致。

建议：`has_long_name` 时先 strcmp 长名，失败再回退 `has_short_name && memcmp`（别名兼容）；大小写敏感维持现状（有测试背书）即可。

#### R5-N5 `fat32_delete_directory_contents` 对每个目录项重读整个 cluster，递归删目录是 O(项数×簇大小) 磁盘 IO ⬜

`src/fs/fat32_dir.c:402-405`：`for (offset...)` 循环体内每轮先 `read_cluster(cluster)` 再 `memcpy` entry——**每处理一个 32 字节目录项就重读一遍整个簇**（sectors_per_cluster 个扇区的 ATA 读）。100 项的目录要 100 次簇读（正常应为 1 次）。重读的原因可推断是 `g_cluster`/`g_sector` 是全局缓冲，递归删除子目录与 `free_cluster_chain`/`mark_entry_and_lfn_deleted` 都会覆写它们——但修法不是逐项重读，而是把当前簇内容拷进栈上缓冲（簇最大 32 KiB，`g_cluster` 已有同尺寸静态缓冲可仿）或把 FAT/目录 IO 改成不 clobber 的局部缓冲。

`rm -rf` 大目录时这是数量级的性能差距（QEMU TCG 下更明显），与已记录的 P2-7（`allocate_cluster` 全 FAT 扫描）同类。

#### R5-N6 `allocate_cluster` 失败路径遗留已分配簇 ✅已修（清理失败仍受 I/O 故障限制）

`src/fs/fat32_core.c`：分配簇时先将 FAT 项标为 EOC，再清零数据区。此前数据扇区写失败后未释放簇；另外，更新备份 FAT 失败也可能发生在主 FAT 已提交 EOC 之后。

修复：以上两种失败均尝试把候选簇恢复为 FREE；回滚失败时输出诊断并停止本次分配，不再继续扫描后向调用方伪装成可正常继续。`test/c/test_fat32_link_fail.c` 增加备份 EOC 写失败、回滚成功重试及回滚失败场景；测试由 `test/shell/test_fat32_link_fail.sh` 纳入 `make test`。

限制：若 FAT 写入持续失败，回滚本身无法保证成功；函数返回分配失败，簇可能仍处于主/备份 FAT 不一致状态。

### P3

1. `acpi.c:308-313` `acpi_reset_via_fadt` 在校验 `header.length >= 129` **之前**就读了 `fadt_bytes[128]`（reset_value）和 flags——legacy 116 字节 FADT 会越界读（通常同页已映射故无害，但顺序错误）；`find_fadt_in`/`acpi_map_table` 信任 `header->length` 与表项地址不做上界校验，损坏的固件表可导致映射任意物理页或越出已映射区 #PF（固件可信假设，健壮性项）。
2. `vbe.c:126-141` `vbe_map_framebuffer` 用 `paging_map_page` 按页映射，隐含假设 FB 物理地址页对齐——`phys & ~0xFFF` 会丢弃页内偏移，非对齐 FB 会整体错位（GRUB 通常给对齐地址，属健壮性）。`vbe_putchar` 的 `\t` 用 `(x+4)&~3`，col0→4 而非常规的 8 列制表位，且 x=3→4 只前进 1 格（外观问题）。
3. `syscall.c` user heap：`user_free` 把页还给全局 pmm 池但**不清零**（`pmm_alloc_page` 本身也不清页），下一个所有者 malloc 到的页可能含上一进程残留数据（跨进程信息残留；`calloc` 可规避）；`user_find_free` 首 fit 不拆分，1 页请求可吞掉大块空闲块加剧碎片。
4. `sysfs_fread`（syscall.c:480-500）每次 read 都 `kmalloc(1 MiB)` 并整文件重读——`cat`/`cp` 大文件是 O(n²) IO（与 P2-12 卡死条目同源放大）；`sysfs_fds` 全局表进程退出不回收，8 个 fd 泄漏后 `fopen` 永久 -1（设计使然但无错误区分）。
5. `mini-libc/src/fs.c` `fs_fopen` 只看 `mode[0]`：`"r+"`/`"w+"`/`"a+"` 的 `'+'` 被静默忽略（`"r+"` 实际只读，写入报 EBADF）；`"w"` 不截断靠调用方先 `fs_unlink`（shell 重定向 `>`/`cp` 已这么做，但直接 `fopen(f,"w")` 是 POSIX 违例陷阱）。`fs.c:115-129` `fs_seek_end` 用 `fs_stat` 大小一次读到底，文件 >INT_MAX 或 stat 失败的边缘行为未定义（当前 FAT32_MAX 1 MiB 内安全）。
6. `rtc.c:166-172` `days_in_month` 不校验 month 范围，RTC 返回 month=0/13 时 `days[month-1]` 越界读 → 时间戳垃圾（仅 RTC 损坏时）；`rtc_to_unix_timestamp` 把本地时间当 UTC 处理（RTC 若是本地时区则偏 8 小时，语义未文档化）。
7. `shell.c:54-73` `split_args` 为死代码（仅 `split_line` 被使用），且末尾 `return (char **)argc` 把 int 强转指针返回——即使启用也是 bug；`shell_ring3.c` 复制了 `split_line`/`unescape_arg` 逻辑，两份实现存在漂移风险（已核对当前一致，`cmd_table` 多 `exit` 属预期）。
8. `interrupt.asm` 帧布局复核：irq0/syscall 的 gs/fs/es/ds 保存顺序与 `irq0_resume`/`isr14_switch` 出栈顺序、`mov [esp+44]` 写 `irq_frame.eax` 槽均与 `regs.h` 一致，无问题（本轮专门复核，确认无误）。
9. `boot.asm` 早期 PAE 页表：低 16 MiB identity + 高半区 `C0000000→1MiB` 16 MiB 别名，`rep stosd` 清零 4×512 PDE + 8×512 PTE 计数正确；`boot/paging.asm` `paging_enable`/`paging_load_cr3` 无栈参数错位。CR0.WP 全程未置位——supervisor 可写只读用户页（ELF `memset` 依赖此行为；副作用是内核写 RO 用户页不 fault，属设计取舍，记录备查）。
10. `acpi_shutdown` 失败后的固定端口兜底（0xB004/0x604/0x4004/0xCF9 写 0x2000）在真实硬件上可能有未知副作用，但都在关机路径上、且前面有串口标记，风险可接受。

### 复核结论（本轮确认无新问题）

- **syscall ABI（ah/al 重构）**：`syscall.S` 四 wrapper 栈偏移（klass@+20/op@+24/a1@+28/a2@+32/a3@+36）、`(klass<<8)|op` 编码、callee-saved 保存、`sys_call` 内联 asm 的 `"a"/"c"/"d"/"S"` 约束与 `syscall_handler` 的 `(eax>>8)&0xFF`/`eax&0xFF` 解码逐一吻合；`restart = klass<<8|op` 回写 eax 槽使 yield/sleep/gets 重启重派发原 class+op 正确。
- **yield-restart 契约**：`IO_READ`(gets_rc==2)、`IO_GETCHAR`/`TIME_SLEEP` 的 `frame->eip -= 2` + `syscall_switch_frame` 分流、`syscall_exit_frame`（PROC_EXIT/sigabort）优先级均与 interrupt.asm 的 `.syscall_check_yield`/`PROC_EXIT` 分支衔接正确；`sys_signal_check` 在各阻塞点前置调用顺序正确。
- **sysfs 层**：`sys_user_buffer_ok`/`sys_user_page_ok` 要求 PTE present+USER+（写时）WRITABLE，正确挡住 borrowed <4 MiB identity 与未 demand-map 页；`sys_copy_user_string` 逐页校验+边界；`sysfs_fopen` 的 exists/is_dir/mode 组合、`sysfs_fd_index` 边界、`FS_READDIR` 的 4096 暂存+`a3` 截断、`FS_STAT` 的 -2 目录编码与 mini-libc `fs_stat` 约定一致。
- **user heap**：`user_alloc` 的 `size > HEAP_END-HEAP_START`、`pages` 32 位回绕、`address+pages*PAGE_SIZE` 溢出三重防护；`user_free`/`user_realloc` 的 magic/pages/范围校验与拷贝上限钳制（`cap_pages`）正确；free-list 复用跳过 page0 保 header 可读的一致性设计无误（残留数据问题见 P3-3）。
- **ELF**：`elf32_load` 的 phnum/phoff/filesz/memsz/vaddr 上界、`entry` 必须落在 PT_LOAD+X 段内、image 区间逐页 `get_phys!=0→-6`（顺带挡住 <4 MiB borrowed 页导致的错误加载）、CR3 切换后 memset/memcpy、失败路径 `paging_mm_release` 释放已分配页均正确；`elf_run_vt` 失败语义与注释一致。
- **FAT32 核心**：`fat32_cluster_limit`/`fat_next_cluster`/`fat_set_cluster`（含备份 FAT）的偏移与边界、`free_cluster_chain` 的 count<limit 环检测、`allocate_cluster` 正向路径、`split_path`/`resolve_directory`/`fat32_resolve_path` 的 `.`/`..`/多斜杠归一化、`fat32_move` 的同条目/目录进自身/`..` 指针更新与回滚顺序、`fat32_make_directory` 的 `.`/`..` 项构造（偏移 20/21/26/27 高低 16 位簇号）逐一核对无误（问题项见 R5-N3/N4/N5/N6）。
- **VBE**：`vbe_put_pixel` 越界丢弃+串口日志、`vbe_map_framebuffer` span 上限检查、MB1 信息字段偏移（pitch@96/width@100/height@104/bpp@108/type@109/RGB@112-117）、bpp/mask 重叠校验、per-vt `vbe_ctx` 光标/颜色隔离、`vbe_scroll_up` 像素拷贝与 `vbe_putchar` wrap/scroll 路径一致（R4-N1 的 VGA 侧问题不受影响，VBE 无 scroll_row 概念）。
- **ACPI/RTC/PIT/PIC**：RSDP 签名+20 字节校验和、EBDA→0xE0000-0x100000 扫描、XSDT/RSDT 双路径、FADT 字段偏移（flags@112/reset_reg@116/reset_value@128 与 ACPI 2.0 布局一致）、S5 AML 启发式解析、PM1a SLP_TYP/SLP_EN 位（10-12/13）写入、S4BIOS 备用端口顺序均与 QEMU/PC 规范相符；`rtc_read_time` 的 UIP 双读稳定、BCD/24h/12h PM 标志处理、世纪寄存器与 2000/1900 分界推断正确。
- **mini-libc**：`syscall.S`/`crt0.S`/`setjmp.S` 帧约定、`stdlib.c` xorshift/RDRAND/RDSEED/srand 语义、`xalloc` 头布局与 `hdr_of` 对称性、`realloc` 保留 align、`qsort` median-of-three+小侧递归、`strtol/strtoul` ERANGE、`fs.c` fd 追踪与 `fs_seek_end`、`stdio`/`signal`/`process`/`time`/`console`/`power` 与 syscall 编号映射（前几轮已核，本轮抽查无漂移）。

---

## 第六轮复审新增条目（GDT/TSS 描述符、内核 stdio、mini-libc stdio/fs、shell_ring3、user/elf_demo 汇编）

第六轮基线 `8ff7dca`（HEAD 未变，`make build && make test` 47 项全过），覆盖：`src/arch/x86/{gdt,tss,idt}.c` 描述符布局、`src/lib/stdio.c` 全量、`src/shell/shell.c`/`shell_ring3.c` 命令层、`mini-libc/src/{stdio,stdlib,fs,unistd}.c`、`boot/{user,elf_demo,paging,gdt}.asm`。编号沿用 R6-Nx。

### P1

#### R6-N1 GDT 中 TSS 描述符 16 字节布局被当成 8 字节使用：DF 任务门必然 #GP→三重故障复位，普通 TSS 高半描述符被 DF 描述符污染 ✅已修

`src/arch/x86/gdt.c:6,33` `static struct gdt_entry gdt[7]` 只有 7 项、`gdt_ptr.limit = 7*8-1 = 55`；`gdt_set_entry` 每次只写一个 8 字节 `gdt_entry`。但 **TSS/任务门描述符在 32 位保护模式下固定占 16 字节（两个连续 GDT 槽）**——这是本轮新发现的硬件层错误，比此前 P3-14"DF TSS 与普通 TSS 不重叠"的结论更严重：

- 普通 TSS：选择子 0x28=index5，16 字节描述符占 gdt[5]+gdt[6]（字节 40-55）。`tss_init`（`tss.c:39`）只写了 gdt[5] 低半部；**gdt[6] 高半部随后被 DF TSS 描述符低半部覆写**（`tss.c:55`）——普通 TSS 描述符的 base[63:32]/reserved 字段变成 DF TSS 的 limit/base/access 字节。32 位模式下 CPU 只用低 32 位 base，`ltr 0x28` 碰巧能成功（实测系统正常），属侥幸而非正确。
- DF TSS：选择子 0x30=index6，16 字节描述符应占 gdt[6]+gdt[7]（字节 48-63）。**gdt[7] 根本不存在**（数组越界读到相邻 .bss），且 `limit=55` 使字节 56-63 在 GDT 限制之外——`idt.c:72` 的 `idt_set_task_gate(8, 0x30)` 在 #DF 触发时，CPU 读 GDT 偏移 48 处 16 字节描述符必然越界 → #GP；而 #GP 发生在 #DF 处理过程中 → **三重故障 → 直接复位**，`double_fault_task`（cli;hlt 诊断循环）永远不会执行。

即：为捕获双重故障而设的整套 DF TSS/task gate 机制（`double_fault_tss`、独立栈、`tss_update_cr3`）目前是**完全失效的死代码路径**——真正的 #DF（内核栈溢出、严重损坏）表现为机器无提示重启而非可诊断的 halt。

建议：`gdt` 扩为 9 项（或按需），普通 TSS 占 index5+6（高半 qword 显式清零）、DF TSS 移到 index7+8 并把 `GDT_DF_TSS_SELECTOR` 改为 0x38，`gdt_ptr.limit` 相应改 71；`gdt_set_entry` 或新增 `gdt_set_tss` 显式写两个 qword（低半 descriptor + 高半全零），并在 `tss_init` 后 `str` 验证 DF 选择子可读。

**修复（已落地）**：按建议实施——`gdt` 扩为 `GDT_ENTRY_COUNT=9`（`gdt.h`），`gdt_ptr.limit` 改为 `9*8-1=0x47`（QEMU 串口实测 `gdt_limit = 0x00000047` ✓）；普通 TSS 仍占 index5-6（选择子 0x28 不变），`tss_init` 在 `gdt_set_entry(5,…)` 后显式 `gdt_set_entry(6,0,0,0,0)` 清零高半 qword；DF TSS 移至 index7-8，`GDT_DF_TSS_SELECTOR` 0x30→0x38（`idt.c:72` 任务门随之指向正确描述符），`gdt_set_entry(8,0,0,0,0)` 清高半。`ltr 0x28`/`str` 验证 TR=0x28 正常。DF 选择子无法用 `str` 验证（它不是 TR），但其描述符现位于 GDT limit 内且 16 字节布局完整。`test_architecture_contracts.py` 的选择子断言同步更新 0x30→0x38。`make test` 47/47、`make test-qemu` ALL PASS。

### P2

#### R6-N2 内核 `vsprintf_helper`/`int_to_str_padded`：`%Nd` 宽度直接写入 32 字节栈缓冲，宽度 >~28 即内核栈溢出 ✅已修

`src/lib/stdio.c:54` `char temp[32]`（`int_to_str_padded` 内部）与 126 行 `char buffer[32]`（`vsprintf_helper`）：`int_to_str_padded(buffer, value, base, width, pad)` 的 padding 循环（107-109 行）按 `width` 写 `pad_char`，**width 只受格式串数字域控制、无任何上限**。`printf("%100d", x)` 会向 32 字节栈缓冲写 ~100 字节 → 覆盖返回地址/保存寄存器 → 内核崩溃。当前所有 printf/sprintf 格式串均为编译期字面量且未发现 `%0Nd` 大宽度用法（已 grep 确认无 `printf(argv…)` 动态格式），故为**潜伏**缺陷；但内核侧一旦有人引入宽格式或未来出现格式串注入点即变成可利用栈溢出。mini-libc 侧 `stdio.c` 的 `out_sink`/`fspec` 实现有 `cap` 截断，**不受影响**。

建议：`int_to_str_padded` 内部把 padding 截断到 `sizeof(temp)`，或 `vsprintf_helper` 解析 width 时钳制 ≤31；更稳妥是照 mini-libc 用带容量的 sink 重写内核 printf。

**修复（已落地）**：`int_to_str_padded` 在计算 padding 后钳制 `padding ≤ 31 - total_length`（`str` 为调用方 `buffer[32]`，保证 数字+填充+NUL ≤ 32 字节），`%999999d` 类宽度不再溢出栈缓冲。

#### R6-N3 `sysfs_fwrite` 每次写调用整文件重写：mini-libc 无缓冲 FILE 使 `fprintf`/`fputc` 逐字节写文件 → O(n²) 磁盘 IO ⬜

`src/os/syscall.c` `sysfs_fwrite`：每次 `FS_WRITE` 都 `kmalloc(needed)`→`fat32_read_file` 整文件读入→`memcpy` 覆盖→`fat32_write_file` 整文件写回（每次写都重写整个 FAT32 文件，含 FAT/目录簇更新）。`mini-libc/src/fs.c:200-220` `fs_fwrite` 每次 syscall 最多写 `size` 字节；`mini-libc/src/stdio.c:561-567` `file_putc_raw` 对 REG 文件走 `fs_fputc`→**每字符一次 syscall**。组合后果：`fprintf(f, "%s", buf)` 写一个 N 字节文件 ≈ N 次 syscall × 平均 N/2 字节重写 = **O(N²) 扇区 IO**。10 KiB 文件约 5 万次簇读写，QEMU TCG 下可感知卡顿；`shell_ring3` 的 `copy_file` 用 4 KiB 块故不受影响，但任何用户程序 `fputs`/`fprintf` 写文件都会触发。同类问题前轮已记 `sysfs_fread` 的 O(n²) 读（R5 P3-4），本条是写侧对应项。

建议：短期在 mini-libc `FILE` 加 512B-4K 写缓冲（flush 于 fclose/fflush/缓冲满）；根治需内核 `sysfs_fwrite` 支持真实 seek-write（FAT32 文件簇链定点改写）或至少"尾部追加"快路径（offset==old_size 时跳过整文件读）。

### P3

1. `mini-libc/src/fs.c:213-219` `fs_fwrite` 循环 `done += (size_t)n` 未处理 `n==0`——当前内核 `sysfs_fwrite` 对 size>0 只返回 size 或 -1（已核对 syscall.c:504-533），故 n==0 实际不可达；但若未来内核返回 0（如配额），用户进程将永久空转。`fs_fread` 同位置 `n==0` 正确置 eof。
2. `mini-libc/src/unistd.c:69-95` `write()` 控制台路径按 4096B 分块但 chunk 内含 NUL 时该 chunk 只输出到 NUL 前、`done` 却按整 chunk 计——块内 NUL 之后的字节被**静默丢弃且 write() 返回完整 count**（注释承认 truncate 语义，但未说明丢弃）；二进制数据写 stdout 会丢内容。影响仅限 fd 1/2 且非 fs_owns_fd 的场景。
3. `mini-libc/src/stdlib.c:218` `strtol` 负数分支 `-(long)acc` 在 acc=2147483648（LONG_MIN 边界合法值）时依赖有符号溢出回绕才碰巧正确；`abs(INT_MIN)`/`labs(LONG_MIN)` 同为 UB（标准库通病，记录备查）。
4. `mini-libc/src/stdio.c` `vfscanf` `%s`/`%c` 无 width 时上限分别为 1<<28/1（`%c` 默认只读 1 字符 ✓；`%s` 无 width 时 `lim=1<<28` 依赖调用方提供足够缓冲——POSIX 本就要求 width，调用方责任）；`scan_uint` 无溢出检查，`%u` 超大输入回绕（标准允许）。`sprintf` `cap=0` 无界写——契约使然。
5. `boot/user.asm` 复核：`sub esp,64` 预留 64B，前缀 24B+最多 10 位 PID+`\n`+NUL ≈36B 有余量；`push` 序列化数字发生在 `edi=esp` 写串之后、压栈方向向低地址不与缓冲重叠；`div ebx` 前 `xor edx,edx` ✓。仅 `user_prefix` 字符串 "procss_id" 拼写错误（外观）。
6. `boot/elf_demo.asm` 复核：ELF 头 52B+Phdr 32B=84<0x100 对齐填充正确，p_vaddr=p_paddr=0x500000、flags=5(R+X)、`bye_handler-elf_demo_code+0x500000` 的段内重定位正确，SIGINT handler/IO_WRITE/PROC_YIELD 编号与 syscall ABI 一致；`times 0x160-($-elf_demo_start)` 若代码超 0x160 会在**汇编期**报错而非运行期错位，属安全失败。
7. `boot/paging.asm` 复核：`paging_enable` 置 CR4.PAE(0x20)→CR3→CR0.PG 顺序正确；`paging_load_cr3` 仅切 CR3 依赖"无 GLOBAL 页"前提——`paging.c` 未使用 PAGE_GLOBAL 位故 TLB 全失效，正确；未做 `invlpg` 因 CR3 写本身 flush 全 TLB（非 global 项），无遗漏。
8. `src/shell/shell.c` `split_args`（54-73 行）仍为死代码且 `return (char**)argc` 强转——R5 P3-7 已记，本轮确认 `split_line`/`shell_unescape_arg`/`shell_read_line` 编辑逻辑（光标、历史、Ctrl+C、fg 抑制）与 `shell_ring3.c` 移植版逐一比对一致，无新漂移；`disk_path_contains_current`/`cp_recursive_copy` 双缓冲防 fat32 静态簇缓冲 clobber 的设计正确。
9. `src/lib/stdio.c` `gets`/`int_to_str` 复核：`int_to_str` base16 负数按无符号打印（`%x` 语义正确）；`gets` `size<=0` 时 `i<size-1` 恒假→`buf[0]='\0'` 仍写 buf（调用方契约内）；`printd` 无格式化风险。

### 复核结论（本轮确认无新问题）

- **R4-N1 状态**：✅ 已修复——`vt_do_switch` 现对 old vt 同样调用 `vga_text_reset_scroll`（`vt.c`），非活动 vt 的 `scroll_row` 恒为 0。
- **GDT 其余部分**：段选择子宏（kernel code 0x08/data 0x10、user code 0x18/data 0x20，index1-4）、`gdt_load` 的 ds/es/fs/gs/ss 重载+`jmp 0x08:.flush` 远跳、`lgdt` 24-bit 伪描述符、null 段与 access/granularity 组合逐一核对——除 TSS 项外无误；IDT `idt_set_task_gate(8,…)` 的 gate type/selector 编码本身正确，问题在 GDT 目标描述符。
- **`tss.c` 其余字段**：`tss.esp0=stack_top`、`ss0=0x10`、`io_map_base=sizeof(tss)`（无 I/O bitmap→全放行，正确）、DF TSS 的 esp/cr3/eip/eflags=0x202/cs=0x08/ss=ds=es=fs=gs=0x10 与硬件任务切换语义匹配、`str` 验证逻辑正确（验证对象是普通 TSS，恰好是唯一能工作的那条路径）。
- **内核 `src/lib/stdio.c` 其余**：`%s` NULL 跳过、`%%`、未知 specifier 原样输出、`sprintf`/`serial_printf` 路径、`vsprintf_helper` 的 `str`/`output` 二选一契约均正确（仅 R6-N2 宽度溢出）。
- **mini-libc `stdlib.c`**：`xalloc` 16B 头（base/magic/align/size）与 `hdr_of` 对称、align≥8 且 pow2 规整、`ksize` 溢出检查、`realloc` 保留 align、`calloc` 乘法溢出检查、`qsort` median-of-three+小侧递归、`bsearch`、RDRAND/RDSEED/CPUID leaf 探测与 srand 语义——除 P3-3 边角外无误。
- **mini-libc `stdio.c`**：`out_sink` 三路（console/string/FILE）、`snprintf` n==0/NULL 的 1B 丢弃 sink、`in_getch` 行尾合成 `\n` 与 `getchar` 过滤、`in_pushed` 单字符 pushback、`vfscanf` 的 `%*`/width/`%i` base0/`%p`/`%%` 与 EOF 判定（assigned==0&&matched==0&&eof→-1 符合 POSIX）、`fgets`/`fread`/`fwrite`/`fflush` 的 kind 分派（REG/STDIN/STDOUT）——除 P3-1/2/4 外无误。
- **`shell_ring3.c`**：`split_line`/`unescape_arg` 与内核版一致、`path_join`/`path_within`（含 `/` 边界判断——`cp -r / /x` 会被 `dst[slen]=='/'` 判为 within 正确拦截）、`resolve_destination` 依赖 `fs_stat==-2`=目录 的语义正确（已核 `fs.h:18-22` 契约）、`read_dirents` 4096B 静态缓冲+DIRENT_MAX 截断、`read_line` 的 fg_is_other 让位/reclaim/Ctrl+C SIGINT 分派、history 草稿机制、`cmd_write` 先 open 后 unlink 的截断语义——除 R5-N1（rm 保护缺失，已记）外无新问题。
- **`fs.c`/`unistd.c`**：fd 追踪表（16 项>内核 8 fd 上限）、`fs_owns_fd` 路由、`fs_fopen` mode[0] 映射与 `'a'` 的 open 时 seek-end、`fs_seek_end` stat 尺寸读到底、`read`/`write` 的 fd0-2 console 特判、`execve`/`sched_yield`/`getcwd` ABI——除 P3-1/2 外无误。

---

## 实测问题条目（用户现场反馈，编号 FB-Nx）

以下四条来自用户在 QEMU 下的实测（VBE 与 VGA 文本模式分别验证过），非代码走读发现，严重度按影响排序。

### P0

#### FB-4 VBE 模式下非活动 vt 的 ring3 进程输出"穿透"到可见屏，且 ^C/F1 随后失效 ✅已修（穿透根因；^C/F1 失效待现场复验）

**现象**：vt0 上 `run` 运行 ring3 程序（如 snake.elf）后按 F2 切到 vt1，该进程的输出继续出现在 vt1 屏幕上（"指令穿透"）；随后 ^C 与 F1 均无响应。**仅 VBE 复现，VGA 文本模式无此问题**（用户实测确认）。

**已定位的穿透机制（高置信）**：`vbe_target`/`vbe_cur` 是全局指针/上下文，由 `vbe_select(vt)` 在**每次调用时重设**（`vbe.c:95-99`）。PIT IRQ0 的处理函数 `irq_handler`（`isr_handlers.c:13-15`）在**中断上下文**调 `vbe_cursor_tick()`，后者先 `vbe_select(vt_active_index())`（`vbe.c:259`）再擦/画光标。当非活动 vt（vt0）的进程正在 `vbe_putchar` 中——已 select 到 `vts[0].fb` 背景缓冲、正逐像素画字形——PIT 中断抢占并把 `vbe_target`/`vbe_cur` 改成 vt1/scanout，返回后该字符剩余像素、光标擦/画、乃至 `vbe_scroll_up` 全部落到**可见屏幕**上，且借用 vt1 的前景/背景色与光标状态。snake 每 ~120 ms 一帧 × 每帧数百字符，IRQ 每 10 ms 一次，泄漏是持续性的。切换前 render vt == active vt，tick 选中同一 ctx 无害——**这解释了"切换一下 vt1 才开始穿透"的时序**。VGA 免疫是因为其光标闪烁由 CRTC 硬件完成，无 IRQ 上下文的软件 tick。

**次生损害**：被穿透的 putchar 继续用 vt1 的 `vbe_cur->cursor_x/y` 记账，vt1 光标位置被 vt0 进程推进/滚动，屏幕内容被持续破坏；`vbe_put_pixel` 有越界丢弃故不至于直接 page fault，但观感接近死机。

**待确认**：^C/F1 完全失效是 (a) 屏幕被刷垃圾导致"看起来死了"，(b) 竞态进一步破坏了某种内核状态，还是 (c) 独立 bug——需要串口日志复现（panic 会留痕）。复现路径：VBE 模式（`-kernel`+GRUB/`-vga` 提供 fb，或 superdisk 经 GRUB ISO）→ vt0 `run snake.elf` → F2 → 观察 vt1 是否出现 snake 画面 → 等待/按键验证。

**修复（已落地）**：采用方案 B——`vbe_cursor_tick` 是全库唯一 IRQ 上下文 VBE 调用者（`isr_handlers.c:15`），在函数入口保存 `vbe_target`/`vbe_cur`、退出前恢复（`vbe.c:253-280`），并把三段早退重构为单出口保证恢复必然执行。tick 自身的 select+擦/画仍作用于活动 vt scanout（合法的光标闪烁），被抢占的写者 globals 保持不变。`vbe_putchar`/`vbe_scroll_up`/`vbe_clear` 等所有主上下文路径由此免疫。`make test` 47/47、`make test-qemu` ALL PASS。

**待现场复验**：^C/F1 失效若为穿透刷屏的观感下游则随本修复消失；若仍复现需串口日志确认是否为独立根因（panic 会留痕）。复现路径：VBE 模式 → vt0 `run snake.elf` → F2 → 观察 vt1 是否干净 → 验证 ^C/F1。

### P1

#### FB-3 在 vt0 `kill` 掉 vt1 的 shell3 后 vt1 不再自动重启，系统卡死 ✅已修

**现象**：vt0 的 shell3 执行 `kill <vt1 shell3 pid>`（`ps` 可见全局 pid）后，vt1 的 shell3 死亡但**没有被 `vt_ensure_shells` 重拉**，vt1 不可用；用户描述为"直接卡死，没法属于"。

**复现结论**：重拉机制本身无缺陷——VBE/文本模式下 `kill` vt1 shell 均能正常 respawn（`[VT] spawning shell on vt 1`→新 pid→F2 可用）。真实根因是**孤儿进程**：vt1 shell 若曾 `run` 过程序（如 snake），kill shell 后子进程成为孤儿继续在 vt1 上渲染/烧 CPU（VBE 像素渲染极慢，TCG 下尤甚），新 shell 被饿死，vt1 表现为"卡死"。另有观感放大因素：VBE 逐像素渲染在 TCG 下极慢，重拉后 banner/回显需数秒至数十秒才出现。

**修复**：`ring3.c` 新增 `ring3_kill_vt(vt)`——将该 vt 上所有存活非当前进程标记 DEAD 并释放资源；`vt_spawn_shell` 在拉起新 shell 前调用（`vt.c`），boot/重试路径幂等无影响。QEMU VBE 实测：vt1 `run snake.elf`→vt0 `kill 2`→pid4 respawn→vt1 `ps` 显示孤儿 pid3 已 DEAD、新 shell 正常响应。

**遗留观感项**（非 bug）：VBE 逐像素 glyph/scroll 渲染在 TCG 下很慢，真实硬件可接受；如需进一步优化可考虑非活动 vt 跳过像素渲染或脏矩形更新。

### P2

#### FB-2 `fg`/`bg`/`kill` 是全局 pid 命令，但前台槽位按 vt 隔离——跨 vt 操作无归属校验且会偷走对方 vt 的前台 ⬜

`shell_ring3.c` 的 `cmd_fg`/`cmd_bg`/`cmd_kill`（697-737 行）接受任意全局 pid。`cmd_fg`→`proc_set_foreground(pid)`→`ring3_set_foreground`（`ring3.c:477-491`）把 `foreground_pid[processes[i].vt]` 设为 pid——**用的是目标进程自己的 vt，而非调用者所在 vt**。后果：

- 在 vt0 执行 `fg <vt1 某进程 pid>`：实际改的是 `foreground_pid[1]`——vt0 自己的前台不变（命令却打印 "output is now visible"），同时**把 vt1 的前台从其 shell3 手里抢走**→ vt1 shell3 的 `fg_is_other()` 变真、IO_READ/IO_GETCHAR 的 `foreground_pid_vt(vt)==pid` 门控失效→ **vt1 shell 从此无法读键盘**，只能 F 键切走或等进程退出；
- `cmd_bg` 只在 `proc_foreground()==pid` 时归还前台，对跨 vt pid 是纯 no-op 但照常打印 "output is hidden"；
- `cmd_kill` 跨 vt 杀进程本身是合理需求（也是 FB-3 的触发方式），无需限制，但 fg/bg 至少应校验 `ring3_pid_vt(pid) == 当前 vt`。

**建议**：`PROC_SET_FG`/`PROC_SET_BG`（`syscall.c:800-807`）在内核侧加校验——目标进程的 vt 必须等于 `ring3_current_vt()`，否则返回 -1；shell 层 `cmd_fg`/`cmd_bg` 对不属于本 vt 的 pid 打印明确错误而非假成功。

### P3

#### FB-1 `run` 启动程序前不清屏，程序画面与 shell 残留叠加 ⬜

`shell_ring3.c` `cmd_run`（739-751 行）直接 `execve`，全程无 `IO_CLEAR`/`con_clear`。对自带 `con_clear` 的程序（tetris 开局清一次）影响小；对不清屏的程序（snake 差异重绘、guess 等）屏幕上半部残留 shell 提示符/历史输出，观感混乱；程序退出后亦无清屏，最后一帧与新 prompt 直接拼接。内核 shell 的 `run` 同样如此。

**建议**：`cmd_run` 在 `execve` 成功后由程序自行决定（保持现状）；或 shell 在 exec 前 `con_clear()` 一次（代价是 `run` 短进程也清屏）。属观感问题，优先级最低。

---

## 第七轮复审新增条目（fs_lock 重入锁 / GDT TSS 修复复核 / SIGTSTP·SIGCONT 前后台切换 / vt 屏幕快照）

第七轮基线 `376e474..HEAD`（`f2b7fef`），覆盖 11 个新提交：P1-5 `fs_lock` 落地、R4-N1/R4-N2/R5-N1/R6-N1 修复复核、FB-3 孤儿收割、FB-4 `vbe_cursor_tick` globals 保存、Ctrl+Z/SIGTSTP、SIGCONT 前台授予、`IO_CLEAR`/`IO_CURSOR_*` 前台门控、per-vt 屏幕快照（`IO_SCREEN_SAVE/RESTORE` + `vt_screen_save/restore`）、mini-libc `con_save/restore_screen`、snake/tetris 全量重绘。编号沿用 R7-Nx。

### P1

#### R7-N1 `vga_screen_restore` 向非活动 vt 写入非零 `scroll_row`，复活 R4-N1 的 `text_cells` 越界写 ✅（`af37f1a`）

`src/drivers/vga.c` `vga_screen_restore`：无条件执行 `ctx->scroll_row = hdr[2]`（仅钳到 `VT_RING_MAX_SCROLL`）。R4-N1 的不变式是"**非活动 vt 的 `scroll_row` 恒为 0**"——`vga_putchar` 对所有 vt 都用 `(scroll_row + cursor_row) * 80 + col` 索引，非活动 vt 的目标是仅 2000 cell 的 `text_cells`，`scroll_row>0` 即越界写进 `vts[]`/相邻 BSS（与 R4-N1 同机制）。`vt_do_switch` 只在**切入**时 `vga_text_reset_scroll(target)`，并不能阻止 restore 在非活动期间重新写入非零值。

- 快照侧：`vga_screen_save` 保存的是 `ctx->scroll_row`——活动 vt 滚动后（文本模式内核日志几乎必然 scroll_row>0）snap 里就带非零值；vt 切走后 `scr_buf` 仍保留该值。
- 触发：vt1 活动时 scroll_row>0 → F1 切走（scroll_row 归零）→ vt1 上 fg 进程（vt1 的 foreground_pid 独立于活动 vt）任何时刻调 `con_restore_screen()`——`IO_SCREEN_RESTORE` **无前台门控**（见 R7-N2），后台进程同样可达；shell_ring3 的 `read_line` 在"本 vt 前台易主后收回"路径也会自动调。restore 后 `scroll_row=旧值>0`，下一次 putchar（shell 重画 prompt 都算）立即越界。
- 修复方向：`vga_screen_restore` 中 `ctx->scroll_row = (vt == vt_active_index()) ? clamp(hdr[2]) : 0`；或在 `vt_do_switch`/`vt_screen_restore` 入口对非活动 vt 强制清零。VBE 路径无此概念（无 scroll_row）。

### P2

#### R7-N2 `IO_SCREEN_SAVE`/`IO_SCREEN_RESTORE` 未做前台归属门控，后台进程可覆写快照/重绘可见屏 ✅（`af37f1a`）

`src/os/syscall.c:683-688`：两个新 op 直接调 `vt_screen_save/restore`，没有像 `IO_CLEAR`/`IO_CURSOR_SET`/`IO_CURSOR_HIDE/SHOW`（本轮刚补的门控，`:649-678`）那样校验 `ring3_current_pid() == ring3_foreground_pid_vt(current_vt)`。后果：

- 后台进程 `con_restore_screen()` → `vga/vbe_screen_restore` 直接把快照写回**活动 vt 的 scanout/文本环**（`vt_vbe_target`/`vt_text_target` 对活动 vt 返回可见缓冲）→ 任意时刻擦掉 shell 当前画面；
- 后台进程 `con_save_screen()` → 覆盖 per-vt `scr_buf`，可能把"shell 已恢复后的画面"存成快照，干扰下次前台交接的恢复语义；
- 与 f2b7fef "display syscalls by foreground" 的策略不一致——同一类操作一半有门一半没有。

修复：两个 case 复用同一前台判定（`pid==0 || pid!=foreground_pid_vt` → 返回 0/-1）。注意门控按**本 vt 前台**而非活动 vt 判定，与既有 IO_WRITE/IO_CLEAR 语义一致；R7-N1 的 scroll_row 问题仍需单独修（前台进程在非活动 vt 上 restore 同样触发）。

#### R7-N3 `vt_screen_save` 的 `scr_buf` 扩容/释放序列在 IRQ 使能下执行，与并发 save/restore 存在 double-free/UAF 窗口 ✅（`af37f1a`，残留 P3 见 R8-N2）

`src/drivers/vt.c:351-372`：`kmalloc → kfree(旧 scr_buf) → scr_buf=nb → scr_cap=size` 整段在 `vt_irq_save()`（cli）**之外**。IRQ0 可在指令间抢占：

- 抢占点 1（`kfree` 之后、`scr_buf=nb` 之前）：`scr_buf` 仍指向已释放块、`scr_cap` 仍是旧值（<size）。另一进程（另一 vt 的 save 不冲突；**同 vt** 的另一个进程或同一进程重入路径——实际同 vt 同时只有一个进程跑 syscall，但 IRQ0 可切到同 vt 的另一个 READY 进程）进入 save，看到 `scr_cap<size` → 再 `kmalloc` + 对同一 `scr_buf` `kfree` → **double-free** 内核堆；
- 抢占点 2（`scr_buf=nb` 之后、`scr_cap=size` 之前）：另一 save 见旧 cap → 分配 nb2 并 `kfree(scr_buf)`——恰好释放**新**缓冲 → 后续 `vbe/vga_screen_save` 往已释放块写 4 MiB 像素；
- `vt_screen_restore` 的 `scr_buf!=0 && scr_valid` 预检同样在 cli 之外：预检通过后被抢占，save 方完成换 buf，restore 在 cli 内从**已释放**的旧指针 memcpy → UAF 读（内容写进屏幕，泄漏内核堆数据到显示器——信息泄漏+画面垃圾）。

窗口只有几条指令、需 IRQ0 恰好落入，属低概率高后果。修复：把整个 save（含扩容）放进 `vt_irq_save` 临界区（kmalloc 本身可在 cli 下执行，heap 无睡眠点），或先分配新块→cli 内原子换指针→cli 外释放旧块；restore 把预检移进 cli 区内。

### P3

1. `vt_spawn_shell` 在 `spawn_failed` 检查处提前 return，**先于** `ring3_kill_vt`——永久失败 vt 上的孤儿进程永远不会被收割（FB-3 修复对该路径不完整）；瞬时重试路径每次 spawn 前都会先杀光本 vt 进程再拉起，语义正确但值得注释说明"重试也会清场"。
2. mini-libc `kill()` 的 errno 映射漏 `SIGCONT`：`kill(pid,SIGCONT)` 失败时返回 EINVAL 而非 ESRCH（`signal.c:34-38` 只列 INT/KILL/TSTP）。同时 `ring3_signal_send` 用 `SIG_VALID` 校验，`SIGCONT` 实际可通过 `kill()` 投递（默认 IGN，无害）——`docs/*/13-signals.md` 写"仅接受 SIGINT/SIGKILL/SIGTSTP"与实现不符，需同步。
3. `fs_lock` 只保证**单次** `fat32_*`/`SYS_FS` 调用原子；内核 shell 复合命令（`cp -r` 两趟遍历、`cat` 的 stat+read、`mv` 的 resolve+move）在多次加锁调用之间仍可被 IRQ0 切走、由 ring3 进程改盘：目录在 count/fill 两趟之间漂移 → `filled!=total` 报错（已有防护）；`g_cwd` 在已解析绝对路径使用前被 `FS_CHDIR` 改掉不影响正确性（路径已物化），仅影响后续相对路径解析。属可接受的残余竞争，建议在 `fs_lock.h` 注释中声明"锁粒度=单次 FS 操作"。
4. `ring3_foreground_release` 的父回退只认父进程 `READY/RUNNING`，不含 `SLEEPING`——Ctrl+Z 时若 shell3 正在 `TIME_SLEEP`，fg 槽落 0，直到父进程醒来走 `reclaim_foreground`/`proc_set_foreground`（接受 SLEEPING）才恢复，期间 `fg_is_other()` 为假、无害但有空窗。另：release 路径**不发 SIGCONT**（只有 `ring3_set_foreground` 发）——若父进程是装了 SIGCONT handler 的全屏程序，"被收回前台"这一事实它收不到通知。
5. keyboard.c Ctrl+Z 在 `fg==0`（内核 shell 持有终端）时同样 `return` 吞掉按键——与 Ctrl+C 留 `KEYBOARD_KEY_SIGINT` 字节给内核 shell 的策略不对称；内核 shell 按 Ctrl+Z 完全无反应（观感）。`path_absolute`/`rm_check_target` 在组合路径超 `PATH_MAX*2` 时 fail-open（`path_absolute` 返回 -1 → 检查跳过）——超长路径 FAT32 本就拒绝，风险极低。
6. SIGTSTP 语义为 POSIX `bg` 而非 `stop`：进程释放前台后**继续运行**（snake 仍按 120 ms 节奏渲染，被 IO_WRITE 前台门控丢弃输出但烧 CPU）。文档已写明，记录备查；如需真 stop 需新增 SLEEPING-like STOPPED 态。

### 复核结论（本轮确认无新问题）

- **fs_lock 正确性**：`fs_lock_enter` 仅在 depth==0 时保存 EFLAGS 并 cli，嵌套不重复保存；`fs_lock_leave` depth 归零且保存的 IF=1 才 sti——与调用方原 IF=0 的上下文（vt spawn、panic 路径）兼容。15 个有状态公开入口全部 `_impl`+wrapper（fat32.c 11 + fat32_dir.c 4），`utf16LE_to_ascii`/`ascii_to_utf16LE` 为纯函数不锁、`fat32_init`/`fat32_mounted` 为启动期/只读不锁，覆盖完整无遗漏。`sys_fs_dispatch` 整体持锁使 `sysfs_fds`/`g_cwd`/readdir ctx 在单 syscall 内原子；dispatch 内对 fat32 wrapper 的嵌套加锁 depth 计数正确。`fat32_list_directory` 回调约束（禁文件 I/O）在 cli 下仍成立——`sysfs_readdir_cb`/`cp_*_callback` 均只写内存。
- **R6-N1 修复**：`gdt[GDT_ENTRY_COUNT=9]`、limit=0x47、普通 TSS index5-6（gdt[6] 显式清零高半）、DF TSS 移 index7-8（选择子 0x38，`idt.c` 任务门同步）、高半 qword 清零——与 16 字节 TSS 描述符布局一致，DF 路径不再越界。
- **R4-N1 修复**：`vt_do_switch` 对 old vt 同样 `vga_text_reset_scroll`（vt.c:264），切出后 scroll_row=0；但 R7-N1 的 restore 路径绕过了该不变式。
- **R4-N2 修复**：bootloader 上限 14336 扇区与 Makefile 两处断言（boot.img 15 MiB / superdisk 7 MiB）一致，`kernel_size` patch 与 raw 区计算吻合。
- **FB-4 修复**：`vbe_cursor_tick` 入口保存 `vbe_target`/`vbe_cur`、出口恢复，重构为单出口无早退泄漏；tick 期间 select 到活动 vt 的行为本身合法。
- **Ctrl+Z/SIGTSTP**：ISR 内 `ctrl_pressed && (c=='z'||'Z')` 位于修饰键翻译之后、入队之前；set1/set2 断码、F1/F2、扩展键均不受影响；`fg==0` 时仅吞键不投信号。SIGTSTP DFL→`ring3_foreground_release`（仅持有槽位时生效）→父回退；catchable/`SIG_IGN` 分支正确；`SIG_CONT` DFL→`SIG_DEFAULT_IGNORE`→`sig_fatal_default`=false→pending 清除，不会误杀。
- **SIGCONT 时序**：`ring3_set_foreground` 先写 `foreground_pid` 再 `irq_restore` 后 `ring3_signal_send`——投递发生在前台已生效之后，handler 内 `con_cursor_hide` 的前台门控必然通过；`signal()`/`kill()`/头文件三处 SIG 集合一致（除 R7-N3#2 的 errno/文档小漂移）。
- **快照机制其余部分**：`vt_screen_save` 的 size 计算（VBE=`sizeof(vbe_ctx)+vbe_scanout_bytes()`≤stride 4 MiB+ε；文本=8+4000B）、`scr_cap` 复用、cli 包裹 memcpy、`vbe_ctx` 无指针字段可安全 memcpy、活动/非活动 vt 分别取 scanout/私有 backing——除 R7-N1/N3 外正确。`vt_screen_restore` 对活动 vt 的 `vga_apply_start/cursor_shape/update_cursor` 三连正确；`vt_do_switch` 与快照正交（switch 拷贝 fb↔scanout，restore 写目标侧）。
- **前台门控（f2b7fef）**：`IO_CLEAR`/`IO_CURSOR_SET/HIDE/SHOW` 的 `pid==0 || pid!=foreground_pid_vt(current_vt)` 判定与 IO_WRITE/IO_READ 既有门控一致；`IO_CURSOR_GET`/`IO_CONSOLE_INFO` 只读放行合理；内核态 `sys_call` 调用返回 0 不产生副作用。
- **shell 层**：`screen_takeover` 每次易主置 1、空行收回时消费一次（不每 prompt 恢复）、`reclaim_foreground` 仅在 `proc_foreground()<0` 时调用避免每次 prompt 打 PROC_SET_FG；`cmd_bg` 改为"非前台 pid 显式报错"修掉了 FB-2 的假成功（跨 vt fg 仍未校验，FB-2 条目保持 ⬜）；`path_absolute`/`path_is_cwd_or_ancestor` 的 `.`/`..` 折叠、`/` 边界前缀比较、根特判逐路径核对正确（含 `rm -f .`/`..`/`/`、cwd 内外、超长 fail-open 见 P3#5）。
- **mini-libc**：`signal()` 放行 SIGCONT/SIGTSTP、`on_sigcont` 置 `need_full_redraw`+`memset(prev/sh,0)` 强制全量重绘、`con_save/restore_screen` 走 `syscall0(SYS_IO,…)` 与 ABI 一致；snake/tetris 的 diff/shadow 失效逻辑正确。
- **验证**：`make build` 通过；`make test` 47/47 通过（含更新后的 GDT 选择子契约）。未运行 `make test-qemu`。

---

## 第八轮复审（`af37f1a`：R7 修复落地复核）

第八轮基线 `f2b7fef..HEAD`（`af37f1a`，1 个提交）：R7-N1/N2/N3 修复 + `ring3_foreground_release` 补发 SIGCONT + Ctrl+Z 无前台 COM1 日志 + shell_ring3 reclaim/restore 顺序调整。编号沿用 R8-Nx。

### 复核结论（本轮确认修复正确）

- **R7-N1**：`vga_screen_restore` 改为 `ctx->scroll_row = (vt == vt_active_index()) ? hdr[2] : 0`（`src/drivers/vga.c:483`）——非活动 vt 恒 0，`text_cells` 2000-cell 越界写路径关闭；活动 vt 仍走 `VT_RING_MAX_SCROLL` 钳制，`vga_apply_start/cursor_shape/update_cursor` 仅活动 vt 执行，不变式恢复。
- **R7-N2**：`IO_SCREEN_SAVE/RESTORE` 与 `IO_CLEAR`/`IO_CURSOR_*` 同一前台判定（pid==0 或非本 vt 前台 → -1，`src/os/syscall.c:683-698`）；内核态 `sys_call` 调用同样被拒（返回 -1、无副作用）。`shell_ring3 read_line` 改为先 `reclaim_foreground()` 再 `con_restore_screen()`（`src/shell/shell_ring3.c:351-362`）——自授权不重拍快照、门控在 fg 生效后才执行，`proc_foreground()<0`（fg==0 空窗）与 `fg==self`（自动回退）两条路径都能通过门控。
- **R7-N3**：`vt_screen_save` 的 cap 检查/`kmalloc`/`kfree`/指针交换整体移入 `vt_irq_save` cli 区，`vt_screen_restore` 预检同步移入（`src/drivers/vt.c:356-391`）。`kmalloc`/`kfree`/`heap_*` 无内部锁也无睡眠点，cli 下执行安全（单 CPU，IRQ0 是唯一抢占源）；double-free/UAF 窗口关闭。
- **SIGCONT 补发**：`ring3_foreground_release` 父回退成功时 `ring3_signal_send(parent, SIGCONT)`（`src/os/ring3.c:78`）；`ring3_signal_send` 自身 `irq_save`，可在 terminate/kill/kill_vt/signal_scan 的 cli 上下文安全嵌套调用；父进程限定 READY/RUNNING（SLEEPING 空窗为 R7 P3#4 已知残留）。
- **Ctrl+Z 无前台**：ISR 内 `serial_print("[kbd] Ctrl+Z ignored: no foreground process")` 记 COM1，不再静默吞键（内核 shell 屏幕上仍无回显，观感不变；见观察项）。
- **验证**：`make build` 通过；`make test` 47/47 通过。未运行 `make test-qemu`。

### P3

#### R8-N1 文档漂移：`af37f1a` 改变了 syscall 门控语义但未同步 docs/agent ⬜

按 agent 工作流"syscall ABI 变更须同改 `04-syscall-abi.md`（双语）"，本提交未动任何文档：

- `docs/{en,zh}/04-syscall-abi.md`：`IO_SCREEN_SAVE`/`IO_SCREEN_RESTORE` 两行未提"仅本 vt 前台进程可调用，后台/内核态返回 -1"；`PROC_SET_FG` 行未提"自授权（a1==调用者 pid）跳过屏幕快照"。
- `docs/{en,zh}/13-signals.md`：`kill()` 仍写"仅接受 SIGINT/SIGKILL/SIGTSTP"（漏 SIGCONT，R7 P3#2 遗留）；SIGCONT 条目只写 `ring3_set_foreground` 为发送方，`ring3_foreground_release` 补发后描述不全。
- `.github/agents/my-os-kernel.agent.md` 仓库地图仍写 ring3.c "only SIGINT/SIGKILL exist"——SIGTSTP/SIGCONT 自 `9407dc0`/`f2b7fef` 起已存在，agent 文件自身过期（工作流第 4 条要求同步）。

#### R8-N2 `vt_screen_save` 的 `scr_valid=1` 仍在 cli 区外写入 ⬜

`src/drivers/vt.c:372-374`：`vt_irq_restore(flags)` 之后才置 `scr_valid`。IRQ0 在间隙内可切到同 vt 上另一个已是前台的进程执行 `IO_SCREEN_RESTORE`，看到 `scr_buf` 已更新但 `scr_valid==0` → 返回一次 -1（快照实际有效）。后果仅为偶发一次恢复失败、无内存损坏；把该赋值移入 cli 区即可消除。

#### R8-N3 SIGCONT 触发面扩大到"任何前台回退"（含子进程正常退出/被杀）⬜

`ring3_foreground_release` 的父回退现在无条件补发 SIGCONT——不只 Ctrl+Z/SIGTSTP，子进程 `exit`/`kill`/致命信号死亡同样触发。装了 SIGCONT handler 的应用会在每次子进程被回收时收到通知（"重新获得控制台"语义成立，与 `ring3_set_foreground` 契约一致）；snake/tetris 不 spawn 子进程、shell3 未装 handler，实际无影响。记录备查；如需严格 POSIX 语义应区分 release 原因。

### 观察项（不立项）

- keyboard.c 新增 `serial_print` 位于 IRQ1 上下文：若内核正处于另一条 `serial_print` 中途被 IRQ1 抢占，两段输出会交错成乱码行——纯 COM1 日志观感问题；TX 等待有 `SERIAL_TX_TIMEOUT` 上限不会卡死。
- `IO_SCREEN_SAVE/RESTORE` 门控返回 -1，而 `IO_CLEAR`/`IO_CURSOR_*` 门控返回 0——同类"后台丢弃"两种返回约定；前者有真实失败语义可辩护，仅记录不一致。
- R7 P3#4 的 SLEEPING 父进程空窗仍在（回退仅认 READY/RUNNING）；R7 P3#5 的 Ctrl+Z 吞键策略不变（现已有 COM1 日志）；R7 P3#2 的 mini-libc `kill()` errno 映射与 `docs/*/13-signals.md` 信号集合不一致仍未修（并入 R8-N1）。

---

## 第九轮复审（`65cc5b7`：信号栈与 trampoline 边界加固）

第九轮基线 `58b0ecc..HEAD`（`65cc5b7`，1 个提交）：复核伪造用户栈指针防护、信号帧页权限检查、ELF trampoline 冲突拒绝及新增 QEMU 回归场景。

### 修复复核

- **信号帧范围校验**：`sig_deliver` 在写入前计算 8 字节帧位置，并要求其完整落在当前进程的 `[user_stack_top - USER_STACK_SIZE, user_stack_top)` 私有栈区间；越界时标记进程 DEAD，当前进程由调度器在内核 CR3 下回收，非当前进程立即释放资源。
- **用户可写页校验**：确保信号帧涉及的页面已映射后，通过 `paging_mm_get_pte` 同时确认 `PAE_PRESENT | PAE_USER | PAE_WRITABLE`，避免在目标 CR3 下经 supervisor 或只读映射写入。合法用户栈仍可按需补映射缺页。
- **ELF trampoline 冲突**：`elf32_load` 在遍历 `PT_LOAD` 时拒绝与 `[USER_SIG_TRAMPOLINE, USER_SIG_TRAMPOLINE + PAGE_SIZE)` 相交的段，返回专用错误 `-9` 并记录诊断，避免后续映射阶段产生误导性的通用加载/调度失败。
- **回归测试**：新增 `forgesp.elf`，验证伪造 `useresp` 后进程被终止、handler 未执行且内核/Shell 仍可用；新增 `tramp.elf`，验证占用 trampoline 页的段被明确拒绝。
- **验证**：`make test` 47/47 通过；`make test-qemu` 全部通过，包含上述两个新增场景。

---

## 第十轮全仓审计（基线 `58fd3e6`）

本轮审查当前 `dev` 基线的完整实现代码，并复核既有未关闭项。没有修改内核实现；以下问题均为源代码审查发现，现有测试未对相应异常输入或故障条件做注入。

### P1（可能导致数据损坏、系统失去响应或内核 panic）

#### R10-P1-1 `fat_set_cluster` 在单 FAT 卷上把 FAT 副本写入数据区 ✅已修

`src/fs/fat32_core.c:66-82,148-170`：挂载逻辑接受 BPB `Number of FATs` 为 1 或 2，但没有保存该数量；`fat_set_cluster` 每次更新 FAT 项后都无条件把同一扇区写到 `sector + sectors_per_fat`。当卷只有一份 FAT 时，这个地址落在数据区起始处，而非第二份 FAT。分配或释放簇链因此会覆盖数据区扇区；若根目录或文件数据位于被覆盖簇，目录/文件内容会损坏。现有 FAT32 镜像使用两份 FAT，未覆盖该合法卷布局。

建议：保留并检查 FAT 数量，仅在确实存在第二份 FAT 时更新副本；并为单 FAT 镜像添加读写回归测试。

#### R10-P1-2 FAT 链接失败被忽略，覆盖写仍提交完整文件大小 ✅已修

`src/fs/fat32.c:98-105`：写入多簇文件时忽略 `fat_set_cluster(current, next)` 的返回值。若 FAT 扇区读取/写入失败，新簇不会接到已有链尾，但代码仍继续写剩余簇并更新目录项中的完整文件大小。目录项由此指向不完整链，后续读取可能失败或只读到部分内容，未链接的簇也会遗留。该路径与 R10-P1-1 相互独立；现有 ATA 测试替身总是成功，QEMU 集成测试没有磁盘写失败注入。

建议：链接失败时停止提交目录项并回收新链（同时保留/报告回收失败）；加入可注入 ATA 失败的测试。

复核补充（`feature/r10-review-fixes` 及后续回归）：链接失败路径原先只释放 `first` 链。`fat_set_cluster` 先写主 FAT 再写备份 FAT，失败点不同会留下不同状态的孤立簇：主 FAT 未提交时新分配的 `next`（EOC 单例）不在 `first` 链上；备份 FAT 失败时 `next` 已链接。现链接失败同时释放 `first` 与 `next`（后者在已提交情形下重复释放仅重写 FREE，无害）；`allocate_cluster` 在 FAT 项写失败（包括主 FAT 已标 EOC、备份 FAT 写失败）或数据区写失败后也尝试释放候选簇，回滚失败则停止分配并返回失败。`test/c/test_fat32_link_fail.c` 以 ATA 故障注入覆盖主 FAT 链接失败、备份 FAT 链接失败、备份 EOC 写失败后回滚并重试、持续 I/O 故障导致清理失败，共 31 项检查；由 `test/shell/test_fat32_link_fail.sh` 纳入 `make test`。恢复失败仍返回错误，不会误报成功。遗留限制：清理自身遇到持续磁盘故障时无法保证回收，此时错误已返回但簇可能滞留为孤立 EOC。

#### R10-P1-3 不支持关机时 `acpi_shutdown` 返回前没有恢复中断 ✅已修

`src/drivers/acpi.c:382-432`：函数入口执行 `cli`；找不到 FADT、DSDT 中没有 `_S5_` 或 PM1a 控制块地址为零时会直接返回，未恢复调用前的 EFLAGS。Ring 0 shell 的 `cmd_shutdown` 直接调用该函数（`src/shell/shell.c:200-203`），所以在不支持 ACPI S5 的固件上，命令返回后键盘 IRQ 不再处理，shell 表现为卡死。正常 QEMU 固件支持关机，现有测试不覆盖这些返回路径。

建议：保存并恢复原中断状态；只有成功进入不可返回的关机/重启流程才保持中断关闭。

#### R10-P1-4 内核堆忽略页映射失败，低内存时可能写入未映射地址并 panic ✅已修

`src/mm/heap.c:120-154`：`heap_map_new` 分配数据物理页后调用无返回状态的 `paging_map_page`，随后立即在虚拟地址写入堆块头。若映射所需页表分配失败，`paging_map_page` 会直接返回（`src/mm/paging.c:157-160`），堆代码仍解引用未映射地址并触发内核页故障。可达条件包括：heap 扩展跨入尚无页表的 PDE，且剩余物理页不足以同时分配数据页与页表页。现有 OOM 集成场景覆盖 Ring 3 堆，不覆盖该内核堆边界。

建议：让映射操作返回明确状态；逐页验证映射，失败时回滚本次已映射页与物理页并让 `kmalloc` 返回失败。

### P2（边界健壮性/错误传播）

#### R10-P2-1 VBE framebuffer 映射失败未向初始化调用方报告 ✅已修

`src/drivers/vbe.c:127-143,564-565`：`vbe_map_framebuffer` 在跨度超出 framebuffer 窗口时只打印日志并返回；逐页调用 `paging_map_page` 也没有检测映射是否成功。调用方却先将 `vbe_state.valid` 置为 1，再无条件继续初始化并返回成功。后续 `vbe_available()` 因而报告可用，console/VGA 绘制可能访问未映射的 `0xE0000000` 区域并触发页故障。既有 P3-7 关于 framebuffer span 无上限/可覆盖 VT 窗口的描述已过时：当前有 64 位 span 上限检查；本项关注的是拒绝/映射失败后仍标记为有效。

建议：映射函数返回成功/失败，逐页确认映射；任何失败均回滚已映射页并让 VBE 初始化失败、回退文本模式。

#### R10-P2-2 ACPI 表长度和 AML `_S5_` 解析边界未充分校验 ✅已修

`src/drivers/acpi.c:144-165,210-222,257-289`：`acpi_map_table` 在验证表头长度前就读取并据此映射表；`find_fadt_in`/`acpi_find_s5` 对长度直接减去结构头大小，未先确认长度下限，且 AML package/整数读取没有逐次验证仍在 DSDT 边界内。损坏或不符合预期的固件表可导致长度下溢、越界读取/映射，最终在关机/重启解析过程中触发内核页故障或异常扫描。旧 P3-11 将其作为可信固件前提下的加固建议；全仓复核确认这是可导致系统失效的边界，提升为 P2。

建议：校验 SDT 最小/最大长度、地址加法溢出及完整性后再映射；解析 `_S5_` 时对每个 package 长度和对象访问做 DSDT 范围检查。

复核补充（feature/r10-review-fixes）：另发现 `acpi_map_table` 的重复映射误拒——它先经 `acpi_physical_ptr` 映射表头页，随后页遍历会再次映射同一页，而 `paging_map_page` 拒绝覆盖既有 PTE，导致物理地址 ≥4 MiB 的有效 ACPI 表被误判。现 `acpi_physical_ptr` 在映射前用 `paging_get_page_physical` 检查：已有映射解析到目标物理页则直接复用，解析到其他帧仍拒绝（`paging_map_page` 不覆盖既有 PTE 的行为未放宽）；同时增加 VA 回绕防护，页遍历改用 64 位计数器覆盖接近 4 GiB 的表。`test/c/test_acpi_map.c` 用 mmap 仿真直接映射区，覆盖表头页已映射+跨页表、整表已映射复用、冲突映射仍被拒、接近直接映射上限及 4 GiB 边界共 9 项检查（临时回退修复可复现 4 项失败）。遗留限制：32 位直接映射只能覆盖约 1 GiB 物理地址以上的 ACPI 表，超出部分仍无法映射（固件表通常位于低地址，不影响 QEMU/常见硬件）。

### 历史项状态订正

- 旧 P3-7 的 framebuffer span 窗口检查已实现，但映射失败未传播的问题仍开放，见 R10-P2-1。
- 旧 P2-9 的 `vt_alloc_fb`：物理页分配中途失败会泄漏此前映射页；该分支在 `fb_ready` 置位前返回，因此“失败后仍置位”的旧描述不准确。另有 `paging_map_page` 映射失败未检查的独立错误路径。
- 旧第六轮 FAT32 复核曾笼统称“含备份 FAT 的偏移与边界无误”；该结论未覆盖单 FAT 卷，现由 R10-P1-1 更正。其余已有未关闭项仍按原状态保留，不能视为本轮回归测试已验证。

### 本轮结论

在当前测试所覆盖的默认 QEMU/双 FAT 镜像/正常内存条件下，构建与测试通过；但 R10-P1-1 至 P1-4 是高优先级修复项，应优先处理。P1-3/P1-4 及 ACPI 边界风险主要影响不支持或异常固件/资源耗尽条件；P1-1/P1-2 直接影响 FAT 数据完整性。审计未执行故障注入或真实硬件验证。
