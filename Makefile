# 最简 Makefile - 自动查找文件
# 检测编译器
CC := $(shell if command -v i686-elf-gcc >/dev/null 2>&1; then echo i686-elf-gcc; else echo gcc; fi)
LD := $(shell if command -v i686-elf-ld >/dev/null 2>&1; then echo i686-elf-ld; else echo ld; fi)

# 检测 nasm
AS := $(shell if command -v nasm >/dev/null 2>&1; then echo nasm; else echo "nasm not found"; exit 1; fi)

# 检测 ar
AR := $(shell if command -v i686-elf-ar >/dev/null 2>&1; then echo i686-elf-ar; else echo ar; fi)

# 检测 objcopy / gdb（裸机工具链缺失时回退到宿主 binutils/gdb）
OBJCOPY := $(shell if command -v i686-elf-objcopy >/dev/null 2>&1; then echo i686-elf-objcopy; else echo objcopy; fi)
GDB := $(shell if command -v i686-elf-gdb >/dev/null 2>&1; then echo i686-elf-gdb; else echo gdb; fi)


INCLUDE_DIRS = include include/arch/x86 include/drivers include/fs include/lib \
	include/mm include/os include/shell \
	$(BUILD_DIR)/oldc/include/drivers   # 过渡：oldc.tar.gz 解压后，未迁移 C 消费者仍可 include 归档头文件
CFLAGS = -m32 -ffreestanding -fno-pie -fno-stack-protector -O2 -g \
	$(addprefix -I,$(INCLUDE_DIRS))
CFLAGS += -MMD -MP
BUILD_DIR ?= build

# PANIC_DEMO=1 时内核启动后主动触发 INT3, 用于演示/测试蓝屏
ifdef PANIC_DEMO
CFLAGS += -DPANIC_DEMO
endif

# KERNEL_PAGEFAULT_DEMO=1 时内核启动后主动触发 ring0 页错误, 用于测试 panic 路径
ifdef KERNEL_PAGEFAULT_DEMO
CFLAGS += -DKERNEL_PAGEFAULT_DEMO
endif

ifdef KEYBOARD_DEMO
CFLAGS += -DKEYBOARD_DEMO
endif

ifdef ELF_DEMO
CFLAGS += -DELF_DEMO
endif

# SCANCODE_SET=1 或 2 时设置键盘扫描码集
ifdef SCANCODE_SET
CFLAGS += -DSCANCODE_SET=$(SCANCODE_SET)
endif

ASFLAGS = -f elf32
LDFLAGS = -m elf_i386 -T linker.ld -nostdlib

# 自动查找所有 .c 和 .asm 文件
# p2l 内核源：src 下的 .py 由 p2l 转译为独立 TU 编译。
# 被 .py 替换的 .c 存档在 oldc.tar.gz（不参与编译）；若同名 .c 仍留在
# src/ 下也会被排除，避免符号重复。
# 归档头文件（oldc/include/）解压到 $(BUILD_DIR)/oldc 供 C include。
OLDC_STAMP = $(BUILD_DIR)/oldc/.stamp
$(OLDC_STAMP): oldc.tar.gz
	mkdir -p $(BUILD_DIR)
	tar -xzf $< -C $(BUILD_DIR)
	touch $@
PY_SRCS = $(shell find src -type f -name '*.py' -print)
C_SRCS_ALL = $(filter-out src/shell/shell_ring3.c,$(shell find src -type f -name '*.c' -print))
C_SRCS = $(filter-out $(patsubst src/%.py,src/%.c,$(PY_SRCS)),$(C_SRCS_ALL))
ASM_SRCS = $(filter-out boot/gdt.asm boot/paging.asm boot/bootloader.asm,$(wildcard boot/*.asm))

# 自动生成目标文件列表
C_OBJS = $(patsubst src/%.c, $(BUILD_DIR)/%.o, $(C_SRCS))
PY_OBJS = $(patsubst src/%.py, $(BUILD_DIR)/%.o, $(PY_SRCS))
DEPFILES = $(C_OBJS:.o=.d)
ASM_OBJS = $(patsubst boot/%.asm, $(BUILD_DIR)/%.o, $(ASM_SRCS))
ASM_OBJS += $(BUILD_DIR)/gdt_asm.o
ASM_OBJS += $(BUILD_DIR)/paging_asm.o
OBJS = $(ASM_OBJS) $(C_OBJS) $(PY_OBJS)

ISO = myos.iso
KERNEL = myos.bin
QEMU ?= qemu-system-i386
# qemu64 lacks the NX feature bit; +nx lets the kernel enable
# EFER.NXE and PAE_NX for user pages (R11-P1-4).
QEMU_CPU ?= qemu64,+nx
DISK ?= disk.img
DISK_SIZE ?= 64M
NASM ?= nasm

# 硬盘引导镜像：扇区0-3 为两级 bootloader（MBR），LBA2048 起为内核 raw。
# 内核大小（字节）patch 进 bootloader.bin 尾 4 字节（文件 offset 2044）。
# 注：软盘路径不可行——SeaBIOS 软盘 int13 无 EDD（AH=41h/42h），且
# QEMU 软盘最大 2.88MB，装不下 >5MB 的内核 raw。
BOOTLOADER_BIN = build/bootloader.bin
KERNEL_RAW = build/myos.raw
BOOT_IMG = build/boot.img

# mini-libc 用户态库：编译为静态归档 build/libmyc.a
LIBMYC_CFLAGS = -m32 -std=c11 -ffreestanding -fno-pie -fno-stack-protector -O2 \
	-I mini-libc/include -MMD -MP
# 已迁移 p2l 的 .c 存档在 oldc.tar.gz（oldc/mini-libc/src/）；
# signal_raise.c 是 raise() 的 C 桩（'raise' 是 Python 关键字，
# p2l 无法以此命名函数，signal.py 迁移其余部分）。
LIBMYC_SRCS = mini-libc/syscall.S mini-libc/src/crt0.S \
	mini-libc/setjmp.S \
	mini-libc/src/string.py mini-libc/src/ctype.py mini-libc/src/stdio.c \
	mini-libc/src/errno.py mini-libc/src/fs.c mini-libc/src/time.c \
	mini-libc/src/unistd.py mini-libc/src/stdlib.c \
	mini-libc/src/assert.py mini-libc/src/inttypes.c \
	mini-libc/src/signal.py mini-libc/src/signal_raise.c \
	mini-libc/src/process.c \
	mini-libc/src/console.py mini-libc/src/power.py
LIBMYC_OBJS = $(patsubst mini-libc/%.S,$(BUILD_DIR)/mini-libc/%.o,$(filter %.S,$(LIBMYC_SRCS))) \
	$(patsubst mini-libc/src/%.c,$(BUILD_DIR)/mini-libc/%.o,$(filter %.c,$(LIBMYC_SRCS))) \
	$(patsubst mini-libc/src/%.py,$(BUILD_DIR)/mini-libc/%.o,$(filter %.py,$(LIBMYC_SRCS)))
LIBMYC_DEPFILES = $(LIBMYC_OBJS:.o=.d)
LIBMYC_A = $(BUILD_DIR)/libmyc.a

# Ring 3 用户态 shell：独立 ELF32，链接 libmyc.a，经 run 启动
SHELL3_ELF = $(BUILD_DIR)/shell3.elf
SHELL3_OBJ = $(BUILD_DIR)/shell_ring3_user.o

ifdef HIGHMEM_QEMU_TEST
CFLAGS += -DPMM_QEMU_HIGHMEM_TEST
BUILD_DIR := build/highmem-test
KERNEL := build/highmem-test/myos.bin
endif

-include $(DEPFILES)
-include $(LIBMYC_DEPFILES)

# 构建
build: $(OBJS)
	mkdir -p $(dir $(KERNEL))
	$(LD) $(LDFLAGS) $^ -o $(KERNEL)

# 编译 mini-libc 为静态库 build/libmyc.a
libmyc: $(LIBMYC_A)

shell3: libmyc $(SHELL3_ELF)

$(SHELL3_ELF): $(SHELL3_OBJ) $(LIBMYC_A)
	$(CC) -m32 -nostdlib -static -no-pie -Wl,-e,_start -o $@ $^

$(SHELL3_OBJ): src/shell/shell_ring3.c
	mkdir -p $(dir $@)
	$(CC) $(LIBMYC_CFLAGS) -Iinclude/shell -c $< -o $@

$(LIBMYC_A): $(LIBMYC_OBJS)
	$(AR) rcs $@ $^

$(BUILD_DIR)/mini-libc/%.o: mini-libc/%.S
	mkdir -p $(dir $@)
	$(CC) $(LIBMYC_CFLAGS) -c $< -o $@

# 编译 mini-libc p2l 源：--root mini-libc/src --include mini-libc/include
# 使 `from errno import errno` / `from sys.syscall import ...` 可用，
# .pyi 存根提供宏合并与 extern 声明。
# 必须排在 .c 规则之前：同名 .py/.c 并存时 make 按定义顺序取首个
# 前提存在的模式规则，否则会误用 .c 编译。
$(BUILD_DIR)/mini-libc/%.o: mini-libc/src/%.py
	mkdir -p $(dir $@)
	$(P2L) --root mini-libc/src --include mini-libc/include $(P2L_DEBUG) $< -o $(BUILD_DIR)/mini-libc/$*.ll
ifeq ($(P2L_DEBUG),-g)
	$(LLC) -filetype=asm $(P2L_LLC_DEBUG) -o $(BUILD_DIR)/mini-libc/$*.s $(BUILD_DIR)/mini-libc/$*.ll
	python3 tools/p2l/asmfix.py $(BUILD_DIR)/mini-libc/$*.s $(BUILD_DIR)/mini-libc/$*.fix.s
	$(LLVM_MC) -triple=i386 -filetype=obj -o $@ $(BUILD_DIR)/mini-libc/$*.fix.s
else
	$(LLC) -filetype=obj -o $@ $(BUILD_DIR)/mini-libc/$*.ll
endif

$(BUILD_DIR)/mini-libc/%.o: mini-libc/src/%.c
	mkdir -p $(dir $@)
	$(CC) $(LIBMYC_CFLAGS) -c $< -o $@

# mini-libc 示例程序：编译为 build/*.elf，供 disk 目标写入 /home。
# 注意：libmyc 更新后必须重新构建并重新注入磁盘（ABI 变更会让旧 ELF 失效）。
EXAMPLE_ELFS = $(addprefix $(BUILD_DIR)/,$(addsuffix .elf,tetris snake guess))

examples: libmyc $(EXAMPLE_ELFS)

define EXAMPLE_RULE
$(BUILD_DIR)/$(1).elf: mini-libc/examples/$(2) $(LIBMYC_A)
	mkdir -p $(dir $$@)
	$(CC) $(LIBMYC_CFLAGS) $$< $(LIBMYC_A) -o $$@ -nostdlib -static -no-pie -Wl,-e,_start
endef
$(eval $(call EXAMPLE_RULE,tetris,tetris.c))
$(eval $(call EXAMPLE_RULE,snake,snake.c))
$(eval $(call EXAMPLE_RULE,guess,guess_number.c))

test:
	python3 -m unittest discover -s test/python -p 'test_*.py' -v

test-qemu: build shell3
	python3 test/integration/run_qemu_integration.py --qemu "$(QEMU)" --kernel "$(KERNEL)"

test-qemu-highmem:
	$(MAKE) HIGHMEM_QEMU_TEST=1 build
	python3 test/integration/run_qemu_highmem.py --qemu "$(QEMU)" \
		--kernel build/highmem-test/myos.bin

# mini-libc 测试套件：编译全部测试 ELF，注入 FAT32 盘，QEMU 逐个 run
test-libmyc: build
	python3 test/mini-libc/run_tests.py --qemu "$(QEMU)" --kernel "$(KERNEL)" --cc "$(CC)"

# Lean 4 (Lake) 测试工程：test/lean/
test-lean:
	cd test/lean && PATH="$(HOME)/.elan/bin:$$PATH" lake exe myos-mem-test

# p2l 转译器：Python 子语法 -> LLVM IR（LLVM 14 语法，配 llc-14 使用）
# 用法: make p2l IN=tools/p2l/example/test.py [OUT=build/test.ll]
# 不给 OUT 时输出到 stdout
P2L ?= python3 tools/p2l/main.py
# make build P2L_DEBUG=-g：p2l 源生成 DWARF（配合 qemu -s -S 用 gdb 调内核）
P2L_DEBUG ?=
# -g 时给 llc 加 frame-pointer：让 prologue 成为 gdb 可识别的
# 标准帧序言（辅助回溯）；行号补丁由 asmfix.py 在 .s 层完成
P2L_LLC_DEBUG = $(if $(P2L_DEBUG),-frame-pointer=all,)
LLVM_MC ?= llvm-mc-14
LLC ?= llc-14
p2l:
	@test -n "$(IN)" || { echo "usage: make p2l IN=<input.py> [OUT=<output.ll>] [P2L_DEBUG=-g]"; exit 1; }
	$(P2L) $(P2L_DEBUG) $(IN) $(if $(OUT),-o $(OUT),)

# p2l 完整流水线：.py -> .ll -> .o -> .elf（链 libmyc.a，入口 _start）
# 用法: make p2l-exe IN=tools/p2l/example/test.py [OUT=build/test.elf]
p2l-exe: $(LIBMYC_A)
	@test -n "$(IN)" || { echo "usage: make p2l-exe IN=<input.py> [OUT=<output.elf>]"; exit 1; }
	mkdir -p $(BUILD_DIR)
	$(P2L) $(IN) -o $(BUILD_DIR)/p2l-tmp.ll
	$(LLC) -filetype=obj -o $(BUILD_DIR)/p2l-tmp.o $(BUILD_DIR)/p2l-tmp.ll
	$(LD) -m elf_i386 -nostdlib -e _start -o $(if $(OUT),$(OUT),$(BUILD_DIR)/p2l.elf) \
		$(BUILD_DIR)/p2l-tmp.o $(LIBMYC_A)

# p2l libmyc 游戏/示例：.py -> .ll -> .o -> .elf（链 libmyc.a，入口 _start）
# --include mini-libc/include 让 stdlib/time/syscall 等 .pyi 存根提供
# 类型化 extern 声明；libmyc 实现仍以静态库链接，不重复编译进 ELF。
# 用法: make blibc-game IN=mini-libc/examples/guess_number.py [OUT=build/guess.elf]
blibc-game: $(LIBMYC_A)
	@test -n "$(IN)" || { echo "usage: make blibc-game IN=<input.py> [OUT=<output.elf>]"; exit 1; }
	mkdir -p $(BUILD_DIR)
	$(P2L) --include mini-libc/include $(IN) -o $(BUILD_DIR)/blibc-game.ll
	$(LLC) -filetype=obj -o $(BUILD_DIR)/blibc-game.o $(BUILD_DIR)/blibc-game.ll
	$(LD) -m elf_i386 -nostdlib -e _start \
		-o $(if $(OUT),$(OUT),$(BUILD_DIR)/$(basename $(notdir $(IN) .py)).elf) \
		$(BUILD_DIR)/blibc-game.o $(LIBMYC_A)

# p2l 宿主机可执行：.py -> .ll -> .o -> gcc -m32 -no-pie 链 glibc。
# 注意区别于 p2l-exe：后者链 libmyc.a 走 MyOS syscall ABI，
# int 0x80 在宿主机落到 ia32 兼容表（IO 全哑）；本目标链接
# 真 glibc，printf/scanf/malloc 正常工作。单文件，不收集依赖。
# 用法: make p2l-host IN=tools/p2l/example/test.py [OUT=build/test-host] [P2L_DEBUG=-g]
p2l-host:
	@test -n "$(IN)" || { echo "usage: make p2l-host IN=<input.py> [OUT=<output>] [P2L_DEBUG=-g]"; exit 1; }
	mkdir -p $(BUILD_DIR)
	$(P2L) $(P2L_DEBUG) $(IN) -o $(BUILD_DIR)/p2l-host.ll
ifeq ($(P2L_DEBUG),-g)
	$(LLC) -filetype=asm $(P2L_LLC_DEBUG) -o $(BUILD_DIR)/p2l-host.s $(BUILD_DIR)/p2l-host.ll
	python3 tools/p2l/asmfix.py $(BUILD_DIR)/p2l-host.s $(BUILD_DIR)/p2l-host.fix.s
	$(LLVM_MC) -triple=i386 -filetype=obj -o $(BUILD_DIR)/p2l-host.o $(BUILD_DIR)/p2l-host.fix.s
else
	$(LLC) -filetype=obj -o $(BUILD_DIR)/p2l-host.o $(BUILD_DIR)/p2l-host.ll
endif
	gcc -m32 -no-pie -o $(if $(OUT),$(OUT),$(BUILD_DIR)/p2l-host) $(BUILD_DIR)/p2l-host.o

# 编译 p2l 内核源：src/**/*.py -> .ll -> .o（--root src 使
# `import drivers.pic` / `from drivers.pic import f` 这类绝对导入可用；
# --include include 对标 C 头文件目录，include/**/*.pyi 是接口存根）。
# 同目录兄弟模块仍走 src_dir 解析。
# 必须排在 .c 规则之前：同名 .py/.c 并存时 make 按定义顺序取首个
# 前提存在的模式规则，否则会误用 .c 编译。
$(BUILD_DIR)/%.o: src/%.py
	mkdir -p $(dir $@)
	$(P2L) --root src --include include $(P2L_DEBUG) $< -o $(BUILD_DIR)/$*.ll
ifeq ($(P2L_DEBUG),-g)
	$(LLC) -filetype=asm $(P2L_LLC_DEBUG) -o $(BUILD_DIR)/$*.s $(BUILD_DIR)/$*.ll
	python3 tools/p2l/asmfix.py $(BUILD_DIR)/$*.s $(BUILD_DIR)/$*.fix.s
	$(LLVM_MC) -triple=i386 -filetype=obj -o $@ $(BUILD_DIR)/$*.fix.s
else
	$(LLC) -filetype=obj -o $@ $(BUILD_DIR)/$*.ll
endif

# 编译 C 文件
$(BUILD_DIR)/%.o: src/%.c | $(OLDC_STAMP)
	mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -c $< -o $@

# 编译汇编文件
$(BUILD_DIR)/%.o: boot/%.asm
	mkdir -p $(dir $@)
	$(AS) $(ASFLAGS) $< -o $@

# 单独编译 gdt.asm
$(BUILD_DIR)/gdt_asm.o: boot/gdt.asm
	mkdir -p $(dir $@)
	$(AS) $(ASFLAGS) $< -o $@

# 单独编译 paging.asm
$(BUILD_DIR)/paging_asm.o: boot/paging.asm
	mkdir -p $(dir $@)
	$(AS) $(ASFLAGS) $< -o $@

# 运行：通过 GRUB ISO 启动并挂载 FAT32 磁盘（内含 shell3.elf，
# 开机由内核监督器自动启动并在退出后重启）
run: iso disk
	qemu-system-i386 -cpu $(QEMU_CPU) -rtc base=utc -boot order=d -cdrom $(ISO) \
		-drive file="$(DISK)",format=raw,if=ide -serial stdio

# 直接 -kernel 启动，不经过 GRUB，仅用于启动链调试
run-kernel: build
	qemu-system-i386 -cpu $(QEMU_CPU) -rtc base=utc -kernel $(KERNEL) -serial stdio

# 无图形界面运行, 串口输出到终端
run-nographic: build
	qemu-system-i386 -cpu $(QEMU_CPU) -rtc base=utc -kernel $(KERNEL) -nographic -serial stdio

run-serial: build
	qemu-system-i386 -cpu $(QEMU_CPU) -rtc base=utc -kernel $(KERNEL) -serial stdio

# FAT32 磁盘镜像布局：
#   /boot/kernel      内核 raw 镜像（仅存档；引导走 GRUB ISO/-kernel）
#   /boot/shell3.elf  Ring 3 用户 shell（内核监督器自动启动）
#   /home/*.elf       用户程序（tetris/snake/guess，存在才写入）
# 镜像不存在才 mkfs 重建；已存在时经 fat32_image.add_disk_layout 原地
# 更新并清掉根目录的旧版同名副本，保留其它手工添加的文件。
disk: shell3 examples $(KERNEL_RAW)
	@if test ! -f "$(DISK)"; then \
		command -v mkfs.fat >/dev/null 2>&1 || { echo "Error: mkfs.fat is required"; exit 1; }; \
		truncate -s $(DISK_SIZE) "$(DISK)"; \
		mkfs.fat -F 32 -n MYOS "$(DISK)"; \
	fi
	@python3 -c 'import sys; sys.path.insert(0, "test/integration"); \
		from fat32_image import add_disk_layout; \
		add_disk_layout("$(DISK)", \
			{"kernel": "$(KERNEL_RAW)", "shell3.elf": "$(SHELL3_ELF)"}, \
			{"tetris.elf": "build/tetris.elf", "snake.elf": "build/snake.elf", \
			 "guess.elf": "build/guess.elf"})'
	@echo "FAT32 disk image ready: $(DISK) (/boot + /home layout)"

run-disk: build disk
	qemu-system-i386 -cpu $(QEMU_CPU) -rtc base=utc -kernel $(KERNEL) -drive file=$(DISK),format=raw,if=ide -serial stdio

# 使用 q35 机型运行（更好的 ACPI 支持）
run-q35: build
	qemu-system-i386 -cpu $(QEMU_CPU) -rtc base=utc -machine q35 -kernel $(KERNEL) -serial stdio

# 使用 q35 机型运行，串口输出到终端
run-q35-nographic: build
	qemu-system-i386 -cpu $(QEMU_CPU) -rtc base=utc -machine q35 -kernel $(KERNEL) -nographic

iso: build
	@mkdir -p iso/boot/grub
	@cp $(KERNEL) iso/boot/
	@echo "set timeout=5" > iso/boot/grub/grub.cfg
	@echo "set default=0" >> iso/boot/grub/grub.cfg
	@echo "set gfxmode=640x480x32" >> iso/boot/grub/grub.cfg
	@echo "set gfxpayload=keep" >> iso/boot/grub/grub.cfg
	@echo "menuentry \"MyOS\" {" >> iso/boot/grub/grub.cfg
	@echo "    multiboot /boot/$(KERNEL)" >> iso/boot/grub/grub.cfg
	@echo "    boot" >> iso/boot/grub/grub.cfg
	@echo "}" >> iso/boot/grub/grub.cfg
	@grub-mkrescue -d /usr/lib/grub/i386-pc/ -o myos.iso iso/ --modules="multiboot biosdisk iso9660"
	@rm -rf iso
	@echo "ISO generated: myos.iso"

debug: build
	@echo "=== QEMU GDB server started on localhost:1234 ==="
	@echo "=== In another terminal: $(GDB) myos.bin ==="
	@echo "=== (gdb) target remote localhost:1234 ==="
	@echo "=== (gdb) b kmain  # set breakpoint ==="
	qemu-system-i386 -cpu $(QEMU_CPU) -rtc base=utc -kernel $(KERNEL) -serial stdio -S -s -no-reboot -no-shutdown

gdb:
	$(GDB) -ex "target remote localhost:1234" $(KERNEL)

run-iso: iso
	qemu-system-i386 -cpu $(QEMU_CPU) -rtc base=utc -machine q35 -cdrom $(ISO) -serial stdio

# 硬盘引导路径：nasm 汇编两级 bootloader，objcopy 出内核 flat binary，
# 组装 boot.img（MBR + kernel_size patch + 16MiB 填充 + 内核 @ LBA2048）。
$(BOOTLOADER_BIN): boot/bootloader.asm
	@mkdir -p $(dir $@)
	$(NASM) -f bin -o $@ $<

$(KERNEL_RAW): build
	@mkdir -p $(dir $@)
	$(OBJCOPY) -O binary $(KERNEL) $@
	@off=$$(nm $(KERNEL) | awk '$$3=="kernel_end"{print $$1}'); \
	if [ -n "$$off" ]; then \
		target=$$((0x$$off - 0xc0000000)); \
		size=$$(stat -c%s $@); \
		if [ $$target -gt $$size ]; then truncate -s $$target $@; fi; \
	fi

$(BOOT_IMG): $(BOOTLOADER_BIN) $(KERNEL_RAW)
	@mkdir -p $(dir $@)
	@ksize=$$(stat -c%s $(KERNEL_RAW)); \
	max=$$(( (16777216/512 - 2048) * 512 )); \
	if [ $$ksize -gt $$max ]; then \
		echo "error: kernel raw $$ksize bytes exceeds boot.img raw region $$max bytes" >&2; exit 1; fi
	truncate -s 16777216 $@
	dd if=$(BOOTLOADER_BIN) of=$@ conv=notrunc
	python3 -c "import struct,os; f=open('$@','r+b'); f.seek(2044); f.write(struct.pack('<I', os.path.getsize('$(KERNEL_RAW)'))); f.close()"
	dd if=$(KERNEL_RAW) of=$@ bs=512 seek=2048 conv=notrunc

boot-img: $(BOOT_IMG)

# superdisk.img：单盘镜像 = MBR bootloader + 内核 raw(LBA2048) + FAT32 分区(LBA16384)
# 分区内容即 $(DISK)；内核起来后 fat32_init 扫描分区表挂载它。
# 内核 raw 区 2048-16383 约 7MiB 上限；stage1 字符串必须避开 sector0 的 446-509。
SUPERDISK = build/superdisk.img
SUPERDISK_PART_LBA = 16384

$(SUPERDISK): $(BOOTLOADER_BIN) $(KERNEL_RAW) disk | build
	@mkdir -p $(dir $@)
	@ksize=$$(stat -c%s $(KERNEL_RAW)); \
	max=$$(( ($(SUPERDISK_PART_LBA) - 2048) * 512 )); \
	if [ $$ksize -gt $$max ]; then \
		echo "error: kernel raw $$ksize bytes exceeds superdisk raw region $$max bytes (LBA2048-$(($(SUPERDISK_PART_LBA)-1)))" >&2; exit 1; fi; \
	sectors=$$(($(shell stat -c%s $(DISK))/512)); \
	size=$$(( ($(SUPERDISK_PART_LBA) + sectors) * 512 )); \
	truncate -s $$size $@; \
	dd if=$(BOOTLOADER_BIN) of=$@ bs=512 conv=notrunc; \
	python3 -c "import struct,os; \
f=open('$@','r+b'); \
f.seek(2044); f.write(struct.pack('<I', os.path.getsize('$(KERNEL_RAW)'))); \
f.seek(446); \
f.write(bytes([0x80,0xFF,0xFF,0xFF,0x0C,0xFF,0xFF,0xFF]) + struct.pack('<II', $(SUPERDISK_PART_LBA), $$sectors)); \
f.write(b'\0'*48); f.close()"; \
	dd if=$(KERNEL_RAW) of=$@ bs=512 seek=2048 conv=notrunc; \
	dd if=$(DISK) of=$@ bs=512 seek=$(SUPERDISK_PART_LBA) conv=notrunc; \
	echo "superdisk.img ready: MBR + kernel@LBA2048 + FAT32@LBA$(SUPERDISK_PART_LBA) ($$sectors sectors)"

superdisk: $(SUPERDISK)

run-superdisk: $(SUPERDISK)
	qemu-system-i386 -cpu $(QEMU_CPU) -rtc base=utc -drive file=$(SUPERDISK),format=raw,if=ide -serial stdio

# 清理
clean:
	rm -rf build $(KERNEL) $(ISO) test/__pycache__ \
		test/python/__pycache__ test/integration/__pycache__

.PHONY: build libmyc shell3 examples test test-qemu test-qemu-highmem test-libmyc p2l p2l-exe blibc-game p2l-host disk run run-kernel run-nographic run-serial run-disk run-q35 run-q35-nographic iso run-iso boot-img superdisk run-superdisk debug clean
