# MyOS 系统调用 ABI（现状记录）

本文档记录当前 `int 0x80` 系统调用接口的实际行为，供 Ring 3 程序和后续 ABI 稳定化工作参考。
定义见 `include/os/syscall.h`，实现在 `src/os/syscall.c`，汇编入口在 `boot/interrupt.asm` 的 `syscall` 桩。

English: [English version](../en/04-syscall-abi.md)

## 调用约定

- 触发方式：执行 `int 0x80`。IDT 门 `0x80` 为 DPL=3 的 32 位陷阱门（trap gate，`idt.c` 中 `idt_set_entry(0x80, syscall, 0x08, 0xEF)`），Ring 3 和 Ring 0（CPL ≤ 3）都可以触发。
- 汇编桩 `syscall`：按 `struct irq_frame` 布局保存寄存器与段寄存器，调用 `syscall_handler`，再复用 IRQ0 的恢复序列返回。
- **寄存器约定**：
  - `eax` 同时打包两个编号：**ah（bit 15–8）= 大类**（`SYS_*`，1–7），**al（bit 7–0）= 子操作号**——即 `eax = (class << 8) | op`
  - `ecx` = 参数 1，`edx` = 参数 2，`esi` = 参数 3；最多 3 个参数，无栈传参
  - `ebx` **不使用**——不作参数、不作返回值；调用方可将其当普通暂存寄存器
  - `eax` 同时承载返回值
  - 除 `eax` 外所有通用寄存器由 `pushad`/`popad` 保证不变
- **中断状态**：陷阱门不清除 IF，handler 继承调用者的中断状态（Ring 3 用户态 EFLAGS 为 `0x202`，即 IF=1）。因此 IRQ0（PIT）和 IRQ1（键盘）可以在 handler 执行期间触发：键盘 IRQ 会把扫描码放入环形缓冲，`IO_READ`/`IO_GETCHAR` 的 `keyboard_wait_key` 阻塞等待因此可以被正常唤醒。IRQ0 命中的是内核态帧（`cs & 3 != 3`），`ring3_timer_switch` 不会在内核系统调用中途切换；进程可以在安全的系统调用边界通过 `PROC_YIELD` 主动让出 CPU。
- **返回值**：`eax`。未定义的大类与已知大类内未知的子操作号都返回 `-1`（`0xFFFFFFFF`）。**没有 errno，错误语义不统一**。
- **Ring 0 调用**：内核可通过 `sys_call(klass, op, arg1, arg2, arg3)`（内联 `int 0x80`，内部把 `(klass << 8) | op` 打包进 eax）或直接 `int 0x80` 调用。内核上下文中 `ring3_current_pid()` 返回 0，因此 `PROC_GETPID` 返回 0，`IO_WRITE` 因前后台检查（要求 `pid != 0`）被静默丢弃。
- C 侧封装：`sys_call` 以及 `sys_malloc`/`sys_calloc`/`sys_realloc`/`sys_free`/`sys_shutdown`/`sys_reboot`/`sys_getpid`（`include/os/syscall.h`）。

## 系统调用大类

| 大类 | 名称 | 子操作 |
|------|------|--------|
| 1 | `SYS_IO` | `IO_WRITE`(1)、`IO_GETCHAR`(2)、`IO_READ`(3)、`IO_CLEAR`(4)、`IO_CURSOR_GET`(5)、`IO_CURSOR_SET`(6), `IO_CONSOLE_INFO`(7), `IO_GETCHAR_NB`(8), `IO_CURSOR_HIDE`(9), `IO_CURSOR_SHOW`(10), `IO_SCREEN_SAVE`(11), `IO_SCREEN_RESTORE`(12), `IO_ECHO_SET`(13), `IO_SCREEN_PRESERVE`(14), `IO_WRITE_ERR`(15) |
| 2 | `SYS_TIME` | `TIME_GET`(1)、`TIME_TO`(2)、`TIME_SLEEP`(3) |
| 3 | `SYS_MEMORY` | `MEMORY_MALLOC`(1)、`MEMORY_CALLOC`(2)、`MEMORY_REALLOC`(3)、`MEMORY_FREE`(4) |
| 4 | `SYS_POWER` | `PWR_SHUTDOWN`(1)、`PWR_REBOOT`(2) |
| 5 | `SYS_PROCESS` | `PROC_GETPID`(1)、`PROC_EXIT`(2)、`PROC_YIELD`(3)、`PROC_LIST`(4)、`PROC_SET_FG`(5)、`PROC_EXEC`(6) |
| 6 | `SYS_FS` | `FS_OPEN`(1) … `FS_READDIR`(12) |
| 7 | `SYS_SIG` | `SIG_KILL`(1)、`SIG_SIGNAL`(2)、`SIG_RETURN`(3) |

## `SYS_IO`（1）

| 子操作 | 名称 | 参数 | 返回 | 职责 |
|--------|------|------|------|------|
| 1 | `IO_WRITE` | `ecx` = `const char *`（NUL 结尾字符串指针） | 成功 0，失败 -1 | 向进程所属虚拟终端的屏幕缓冲输出字符串（上限 `IO_WRITE_MAX` = 4096 字节），并镜像到 COM3（`vga_print` + `serial3_print`，无长度参数，按 NUL 结尾）。字符串先拷入有界内核缓冲，因此非法指针或缺 NUL 返回 -1 而不会 panic。**仅当调用者 PID 等于其 vt 上的 `ring3_foreground_pid_vt()` 时才输出**；后台进程或内核上下文调用被静默丢弃。COM1 只承载内核侧输出——Ring 3 输出不出现在 COM1。 |
| 2 | `IO_GETCHAR` | 无 | 字符 | 阻塞读取单个键盘字符，循环到拿到非 0 字符为止；实际不会返回 0。 |
| 8 | `IO_GETCHAR_NB` | 无 | 字符或 0 | 非阻塞按键轮询：缓冲区有键返回字符，无键或调用者非本 vt 前台进程时返回 0。Ctrl+C 标记字节被静默消费（IRQ1 已投递 SIGINT）。 |
| 3 | `IO_READ` | `ecx` = `char *buf`，`edx` = `size` | 行长度（字节，不含 NUL；0 = 空行），失败 -1 | 从键盘读取一行到 `buf`（内部走 `gets`，带回显）。最多写入 `size-1` 个字符加 NUL；结尾换行被消费**不存入**缓冲区。`size <= 0` 或 `buf` 不完全位于允许的用户地址范围内时返回 -1。阻塞直到收到换行；等待期间经重启契约让出 CPU，行中途也能让出（F2/其它进程保持响应）。 |
| 4 | `IO_CLEAR` | 无 | 0 | 清屏（`vga_clear`）。 |
| 5 | `IO_CURSOR_GET` | 无 | `(row << 16) \| col` | 经 `vga_get_cursor` 返回当前光标位置。 |
| 6 | `IO_CURSOR_SET` | `ecx` = 行，`edx` = 列 | 0 | 经 `vga_set_cursor` 移动光标（VGA 文本与 VBE 模式均可用）。 |
| 9 | `IO_CURSOR_HIDE` | 无 | 0 | 经 `vga_set_cursor_visible(0)` 隐藏调用者所属终端的光标。VGA 文本模式置 CRTC 光标禁用位（寄存器 0x0A bit5，保留 BIOS 光标形状）；VBE 模式停止光标绘制与闪烁。状态按 vt 独立。 |
| 10 | `IO_CURSOR_SHOW` | 无 | 0 | 经 `vga_set_cursor_visible(1)` 恢复光标显示。 |
| 11 | `IO_SCREEN_SAVE` | 无 | 0，失败 -1 | 把调用者 vt 的可见屏幕（VBE 下为帧缓冲像素；文本模式为 80x25 单元格窗口 + 光标行列 + 滚动偏移）快照到按 vt 分配的内核缓冲区。内核在每次把 vt 前台授予某进程时（`PROC_EXEC`、`PROC_SET_FG`、`PROC_RUN_USERCODE`）自动调用；用户程序也可直接调用。 |
| 12 | `IO_SCREEN_RESTORE` | 无 | 0，无快照时 -1 | 把快照写回 vt 显示并恢复光标/滚动状态。该 vt 从未执行过 `IO_SCREEN_SAVE` 时返回 -1。 |
| 13 | `IO_ECHO_SET` | `ecx` = 0/1 | 0 | 设置调用者的按进程 `IO_READ` 行回显标志。0 关闭 `sys_gets` 的 `putchar` 回显（`scanf`/`fgets`/`read(0)` 呈 vim 式裸输入）；进程创建时默认为 1。mini-libc 以 `con_echo()` 暴露。 |
| 14 | `IO_SCREEN_PRESERVE` | `ecx` = 0/1 | 0 | 设置调用者的按进程屏幕保留标志。默认 1：进程退出且仍持有本 vt 前台时，最终画面保留在屏幕上（printf 类程序）。0：`ring3_foreground_release` 会恢复前台交接时拍摄的 vt 快照，把显示回滚——适合全屏程序（游戏、编辑器）。mini-libc 以 `con_screen_preserve()` 暴露。 |
| 15 | `IO_WRITE_ERR` | `ecx` = `const char *` | 同 `IO_WRITE` | 与 `IO_WRITE` 完全一致（同样的前台门控、4096 字节上限、同样的屏幕路径），唯一区别是 COM3 镜像带 `"[STDERR] "` 前缀。stderr 的类 Unix 通道：内核仍只输出原始字节流——颜色由调用方用 ANSI SGR 转义控制。控制台驱动按 vt 解析 `ESC [ … m` 序列：`0` 重置，`30`–`37`/`40`–`47` 设普通前/背景，`90`–`97`/`100`–`107` 设亮色前/背景，`39`/`49` 恢复默认（其余 SGR 参数忽略）；状态存在每个 vt 的 `vga_ctx` 中，同时驱动 VBE 调色板。mini-libc 将 `FILE *stderr`/`write(2,…)` 路由到此。 |

## `SYS_TIME`（2）

| 子操作 | 名称 | 参数 | 返回 | 职责 |
|--------|------|------|------|------|
| 1 | `TIME_GET` | 无 | Unix 时间戳 | `rtc_read_time` + `rtc_to_unix_timestamp`，返回当前 UTC 时间的 Unix 时间戳。 |
| 2 | `TIME_TO` | `ecx` = 有符号偏移（**秒**），`edx` = `rtc_time_t *` 用户缓冲区 | 0 或 -1 | 读取 RTC 并按给定偏移执行 `rtc_convert_timezone`，把结果 `rtc_time_t`（8 字节：秒、分、时、日、月、年）拷贝到用户缓冲区。缓冲区必须通过用户指针校验。 |
| 3 | `TIME_SLEEP` | `ecx` = 时长（**微秒**） | 0；TSC 未校准时返回 -1 | Ring 3 调用方进入 `RING3_PROCESS_SLEEPING` 睡到 PIT tick 截止点（10ms 粒度），让出 CPU 使其它进程与 `vt_service` 得以运行；经 yield-rewind 契约重启 syscall，到期返回 0。挂起信号会提前唤醒（放弃剩余睡眠）；`PROC_KILL` 可杀死睡眠中进程。内核态调用方保留原 TSC 忙等。 |

## `SYS_MEMORY`（3）

| 子操作 | 名称 | 参数 | 返回 |
|--------|------|------|------|
| 1 | `MEMORY_MALLOC` | `ecx` = 字节数 | 用户堆指针，失败返回 0；`size == 0` 返回 0 |
| 2 | `MEMORY_CALLOC` | `ecx` = 元素数，`edx` = 元素大小 | 清零后的用户堆指针，失败返回 0；`ecx*edx` 溢出返回 0 |
| 3 | `MEMORY_REALLOC` | `ecx` = 指针，`edx` = 新字节数 | 新指针，失败返回 0；`ptr == 0` 等价于 malloc，`size == 0` 等价于 free |
| 4 | `MEMORY_FREE` | `ecx` = 指针 | 0；`NULL` 或越界指针被静默忽略 |

用户堆范围：`0x01000000`–`0x40000000`（`USER_HEAP_START`/`USER_HEAP_END`），按页分配并映射为 USER 页；返回指针是块数据区的页对齐起始地址。块元数据（`struct user_heap_node`：start/pages/size/free/next）位于内核空间，由 `kmalloc` 分配——绝不在用户页内，用户代码无法伪造分配器状态。释放后的块所有页面（含首页）都会解除映射并进入按进程划分的空闲链表供复用——野指针访问会直接缺页而非静默写入；`MEMORY_FREE`/`MEMORY_REALLOC` 按 `start_addr` 精确匹配解析指针，其余一律静默忽略。页表或页映射失败时分配返回 0；新分配的物理页和元数据会回收，复用块恢复映射失败时会回收已恢复的页面并继续保持空闲。超过堆跨度的请求在入口直接拒绝（`MEMORY_MALLOC`/`CALLOC`/`REALLOC` 返回 0）。

## `SYS_POWER`（4）

| 子操作 | 名称 | 行为 |
|--------|------|------|
| 1 | `PWR_SHUTDOWN` | ACPI 关机 |
| 2 | `PWR_REBOOT` | ACPI 重启 |

## `SYS_PROCESS`（5）

| 子操作 | 名称 | 参数 | 返回 | 职责 |
|--------|------|------|------|------|
| 1 | `PROC_GETPID` | 无 | 当前 Ring 3 进程 PID | 内核上下文调用时返回 0。 |
| 2 | `PROC_EXIT` | `ecx` = 退出码（已接受，暂不记录） | 不返回 | 终止当前 Ring 3 进程并回收其资源（见下文"进程退出"）。内核上下文调用时退化为普通返回 0。 |
| 3 | `PROC_YIELD` | 无 | 0 | 主动让出 CPU，保存当前 Ring 3 上下文并返回 Shell；进程之后由 PIT 调度恢复。 |
| 4 | `PROC_LIST` | `ecx` = 缓冲区，`edx` = 大小 | 进程数或 -1 | 枚举存活进程为 12 字节记录 `{pid, state, is_foreground}`；`state` 取 `RING3_PROCESS_*` 值（0 未用、1 就绪、2 运行、3 死亡、4 睡眠）。缓冲区须通过用户指针校验且容纳 `count * 12` 字节。 |
| 5 | `PROC_SET_FG` | `ecx` = pid（`0` 取消前台） | 0 或 -1 | 经 `ring3_set_foreground`/`ring3_set_background` 设置或清除前台进程。 |
| 6 | `PROC_EXEC` | `ecx` = FAT32 上的 ELF32 路径 | 0 或 -1 | 读取文件、`elf32_load` 校验装载，并**以前台**调度为 Ring 3 进程（与 Shell `run` 命令同路径）。失败返回 -1；不返回新 pid。 |

## `SYS_FS`（6）

| 子操作 | 名称 | 参数 | 返回 | 职责 |
|--------|------|------|------|------|
| 1 | `FS_OPEN` | `ecx` = 路径字符串，`edx` = 模式 | fd（0–7）或 -1 | 打开 FAT32 文件。模式：`0`=`SYSFS_O_RDONLY`（文件必须存在），`1`=`SYSFS_O_RDWR`（不存在时允许，首次写入时创建）。目录一律拒绝。 |
| 2 | `FS_CLOSE` | `ecx` = fd | 0 或 -1 | 关闭文件描述符。 |
| 3 | `FS_READ` | `ecx` = fd，`edx` = `buf`，`esi` = `size` | 实际读取字节数，EOF 返回 0，失败 -1 | 从当前偏移读取，偏移随读取前进。 |
| 4 | `FS_WRITE` | `ecx` = fd，`edx` = `buf`，`esi` = `size` | 实际写入字节数或 -1 | 仅 `O_RDWR` 描述符可写；按当前偏移写入并前进，文件不足时补零扩展。 |
| 5 | `FS_UNLINK` | `ecx` = 路径字符串 | 0 或 -1 | 删除 FAT32 文件（`fat32_delete_file`）。 |
| 6 | `FS_MKDIR` | `ecx` = 路径字符串 | 0 或 -1 | 创建 FAT32 目录（`fat32_make_directory`）。 |
| 7 | `FS_RMDIR` | `ecx` = 路径字符串 | 0 或 -1 | 删除空 FAT32 目录（`fat32_remove_directory`，不递归）。 |
| 8 | `FS_STAT` | `ecx` = 路径字符串 | 文件大小；目录返回 -2；失败 -1 | 不跟随 fd，直接按路径查询。 |
| 9 | `FS_GETCWD` | `ecx` = `buf`，`edx` = `size` | 路径长度（不含 NUL）或 -1 | 把当前工作目录（含 NUL）复制到用户缓冲区；`size` 必须 ≥ 长度+1。 |
| 10 | `FS_CHDIR` | `ecx` = 路径字符串 | 0 或 -1 | 切换工作目录；目标必须是已存在的目录。 |
| 11 | `FS_RENAME` | `ecx` = 旧路径，`edx` = 新路径 | 0 或 -1 | 移动/重命名文件或目录（`fat32_move`）；两路径均相对当前目录解析。 |
| 12 | `FS_READDIR` | `ecx` = 路径，`edx` = `buf`，`esi` = `size` | 写入字节数或 -1 | 将目录列入用户缓冲区，每行 `d name` / `- name`（`d` = 目录）。先暂存 4 KiB 内核缓冲再拷贝；`size` 截断。 |

## `SYS_SIG`（7）

| 子操作 | 名称 | 参数 | 返回 | 职责 |
|--------|------|------|------|------|
| 1 | `SIG_KILL` | `ecx` = pid，`edx` = 信号编号 | 0 或 -1 | 向进程发送信号（置为 pending）。 |
| 2 | `SIG_SIGNAL` | `ecx` = 信号编号，`edx` = 处理器（0=默认、1=忽略、否则为用户地址） | 0 或 -1 | 设置当前进程对某信号的处置；`SIGKILL` 不可捕获。 |
| 3 | `SIG_RETURN` | 无 | 恢复的 `eax` | 恢复投递信号 handler 时保存的上下文。仅由内核放置的 restorer 桩在 handler 返回后调用；无活动 handler 时返回 -1。 |

## 文件系统调用

- **路径解析**：所有路径参数都是用户态 NUL 结尾字符串，先按*调用进程自己的*工作目录解析并规范化（`fat32_resolve_path_in` 配合 `mm->fs_cwd`，支持相对路径、`.`、`..`），再调用 FAT32。路径最长 127 字符。
- **文件描述符**：每个进程在自己的 `user_mm` 中持有独立 fd 表（`USER_FS_MAX_FDS` = 8 项 `struct user_fs_fd`），fd 是表项下标 0–7，记录解析后的绝对路径与字节偏移——没有内核文件句柄。进程退出/被杀时 `release_process_resources` 调用 `sysfs_close_all` 统一清空，fd 不会泄漏到复用的 mm 槽位。
- **读写语义**：FAT32 层只有整文件读写接口，因此 `FS_READ` 每次调用都重新读取整个文件（≤ `FAT32_MAX_FILE_SIZE` = 1 MiB）到内核缓冲再拷贝偏移处数据；`FS_WRITE` 采用 read-modify-write：读出现有内容、在偏移处覆盖、按 `max(原大小, 偏移+长度)` 整文件写回。大文件/频繁小写性能较差，属已知限制。
- **用户指针校验**：`IO_WRITE`、`IO_READ`、FS 系列调用和 `TIME_TO` 都会校验指针——`IO_WRITE` 经 `sys_copy_user_string` 拷贝（4096 字节上限），`IO_READ`/FS/`TIME_TO` 用 `sys_user_buffer_ok` 检查；非法指针返回 -1 而不是 panic。校验要求页面在当前 `user_mm` 中*已映射*（`paging_mm_get_phys`），而不仅是落在已登记范围内。`IO_GETCHAR` 无指针参数；`MEMORY_FREE`/`MEMORY_REALLOC` 在解引用块头前会把指针范围校验到用户堆内（仍未校验的部分见已知限制）。
- **工作目录**：每个进程的 cwd 是 `mm->fs_cwd`（128 字节绝对规范化路径，初始为 `/`）；`FS_GETCWD`/`FS_CHDIR` 与所有相对路径解析都作用于调用者自己的副本。内核 Shell 保留 `src/fs/fat32.c` 中的 `g_cwd`——用户进程不再共享或干扰它。新启动的进程从 `/` 开始（`PROC_EXEC` 不继承 cwd）。

## 进程退出（`PROC_EXIT`）

`PROC_EXIT` 调用 `ring3_terminate_current()`：释放该进程的用户栈与 ELF 映像页、标记 DEAD、清除前台 PID（若是），并把保存的内核 `irq_frame` 写入全局 `syscall_exit_frame`。`syscall` 桩检测到该值非零时不再 `popad`/`iret` 回用户态，而是把 `esp` 切到该内核帧并复用 IRQ0 的出栈序列直接恢复 Shell 上下文——与 ISR14 杀进程的路径相同。`syscall_exit_frame` 在每次 `syscall_handler` 入口清零。

## 信号

信号机制详见 [13-signals.md](13-signals.md)：信号编号、每进程
pending/blocked/handler 状态、Ctrl+C `SIGINT` 投递、经
`SIG_RETURN` 的用户态 handler 调用、`SIG_KILL`/`SIG_SIGNAL`，
以及当前限制。

## 已知限制（ABI 稳定化前需解决）

- **无 ABI 版本**：大类/子操作号是裸整数，无版本字段。
- **错误语义不统一**：未定义大类与未知子操作返回 `-1`，内存操作失败返回 0（NULL），成功调用各自返回 0/指针/时间戳，调用方需逐个判断。
- **阻塞调用只在等待点让出**：`IO_READ`/`IO_GETCHAR` 期间 IRQ0 照常触发，但 `ring3_timer_switch` 看到的是内核态帧而直接返回。`sys_gets`/`IO_GETCHAR` 的键盘等待与 `TIME_SLEEP` 睡眠都会经 yield 合作式让出：handler 回退 `eip` 越过 `int 0x80`，经 `syscall_switch_frame` 转入保存的内核帧，并返回打包好的 `(class << 8) | op` 字——桩把它写进帧的 `eax` 槽，重启的 `int 0x80` 再从 `ah`/`al` 解出同样的 class/op（`ecx`/`edx`/`esi` 参数保持不动；`ebx` 不属于 ABI）。`sys_gets` 另有按进程保存的续读状态，行中途让出不会丢已读字符；因此输入等待期间其它 Ring 3 进程可以运行，但做非等待工作的 syscall 仍不可被抢占。
- **`IO_READ`/`IO_GETCHAR` 只认键盘**：不经过文件/控制台抽象，且无前台检查——同一 vt 上的后台进程可以消费本应属于前台进程的按键。方向键以控制字节 `KEYBOARD_KEY_UP`/`DOWN`/`LEFT`/`RIGHT`（0x01–0x04）形式下发：`IO_GETCHAR` 将其作为普通字符返回，`IO_READ` 原样写入缓冲区并回显——需要行编辑的调用方应自行过滤或改用 `IO_GETCHAR`。
- **无设备访问接口**（串口、ATA 直访等）；无进程创建/等待类调用（`PROC_EXIT` 已有，`kill` 仍只能由 Shell 发起）。
- `FS_READ`/`FS_WRITE` 为整文件读改写，I/O 复杂度高。
- `IO_WRITE` 的前后台抑制是隐式行为，调用方无法主动选择输出通道。
