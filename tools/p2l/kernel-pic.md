# 内核试点：pic.c 的 p2l 改写

第一个"目前就能改写"的内核文件试点。选 `src/drivers/pic.c` 的理由：

- 50 行、4 个函数，无 struct / 数组 / asm / volatile / 指针运算
- 只依赖 `inb`/`outb` 两个外部调用 + 端口常量——正好落在 p2l 现有能力内
- 覆盖了若干有代表性的映射：`uint8_t/uint16_t`、`?:` 三元、`~` 变通、
  外部模块调用、模块级常量

## C 原文（`oldc.tar.gz` 内 `oldc/drivers/pic.c`，已被 p2l 版取代存档）

```c
#include "io.h"
#include "pic.h"

#define PIC1_COMMAND 0x20
#define PIC1_DATA    0x21
#define PIC2_COMMAND 0xA0
#define PIC2_DATA    0xA1
#define PIC_EOI      0x20

void pic_remap(void) {
    uint8_t mask1 = inb(0x21);
    uint8_t mask2 = inb(0xA1);
    outb(0x20, 0x11);  outb(0xA0, 0x11);
    outb(0x21, 0x20);  outb(0xA1, 0x28);
    outb(0x21, 0x04);  outb(0xA1, 0x02);
    outb(0x21, 0x01);  outb(0xA1, 0x01);
    outb(0x21, mask1); outb(0xA1, mask2);
}

void pic_set_mask(uint8_t irq) {
    uint16_t port = irq < 8 ? PIC1_DATA : PIC2_DATA;
    if (irq >= 8) irq -= 8;
    outb(port, inb(port) | (1 << irq));
}

void pic_clear_mask(uint8_t irq) {
    uint16_t port = irq < 8 ? PIC1_DATA : PIC2_DATA;
    if (irq >= 8) irq -= 8;
    outb(port, inb(port) & ~(1 << irq));
}

void pic_send_eoi(uint8_t irq) {
    if (irq >= 8) outb(PIC2_COMMAND, PIC_EOI);
    outb(PIC1_COMMAND, PIC_EOI);
}
```

## p2l 改写（`src/drivers/pic.py`，已验证可编译并链入内核）

```python
import t, c
import io  # 外部模块：inb/outb 不存在 io.py，剥前缀走 vararg extern

PIC1_COMMAND: c.Define = 0x20
PIC1_DATA: c.Define = 0x21
PIC2_COMMAND: c.Define = 0xA0
PIC2_DATA: c.Define = 0xA1
PIC_EOI: c.Define = 0x20


def pic_remap() -> t.CVoid:
    mask1: t.CUInt8 = io.inb(0x21)
    mask2: t.CUInt8 = io.inb(0xA1)

    io.outb(0x20, 0x11)
    io.outb(0xA0, 0x11)

    io.outb(0x21, 0x20)
    io.outb(0xA1, 0x28)

    io.outb(0x21, 0x04)
    io.outb(0xA1, 0x02)

    io.outb(0x21, 0x01)
    io.outb(0xA1, 0x01)

    io.outb(0x21, mask1)
    io.outb(0xA1, mask2)


def pic_set_mask(irq: t.CUInt8) -> t.CVoid:
    port: t.CUInt16 = PIC1_DATA if irq < 8 else PIC2_DATA
    if irq >= 8:
        irq -= 8
    io.outb(port, io.inb(port) | (1 << irq))


def pic_clear_mask(irq: t.CUInt8) -> t.CVoid:
    port: t.CUInt16 = PIC1_DATA if irq < 8 else PIC2_DATA
    if irq >= 8:
        irq -= 8
    io.outb(port, io.inb(port) & ~(1 << irq))


def pic_send_eoi(irq: t.CUInt8) -> t.CVoid:
    if irq >= 8:
        io.outb(PIC2_COMMAND, PIC_EOI)
    io.outb(PIC1_COMMAND, PIC_EOI)
```

## 语法映射表

| C | p2l | 备注 |
|---|---|---|
| `#include "io.h"` | `import io` | io.py 不存在 → 外部模块，`io.inb` 剥前缀成 `inb(...)` |
| `#define PIC1_COMMAND 0x20` | `PIC1_COMMAND: c.Define = 0x20` | 模块级整型宏，字面量位置内联 |
| `uint8_t` / `uint16_t` | `t.CUInt8` / `t.CUInt16` | stdint.h 的 typedef 在 p2l 用 t.* 注解替代 |
| `void f(void)` | `def f() -> t.CVoid` | `-> t.CVoid` 等价省略返回注解 |
| `uint16_t port = cond ? A : B` | `port: t.CUInt16 = A if cond else B` | 三元 ifexp，两臂只执行一边 |
| `irq -= 8` | `irq -= 8` | AugAssign 直接支持；参数可赋值 |
| `inb(port) \| (1 << irq)` | `io.inb(port) \| (1 << irq)` | 位或/移位已支持 |
| `inb(port) & ~(1 << irq)` | `io.inb(port) & ~(1 << irq)` | `~x` → `xor v, -1`（Invert 已支持） |

## 生成的 IR（要点）

```llvm
define external void @"pic_remap"()
define external void @"pic_set_mask"(i8 %".1")
  %".6" = icmp ult i32 %".5", 8        ; irq < 8（零扩展后无符号比较）
  br i1 %".6", label %"ifexp.then", label %"ifexp.else"
  ...
  %".25" = call i32 (...) @"inb"(i16 %".24")
  %".30" = call i32 (...) @"outb"(i16 %".23", i32 %".29")
declare i32 @"inb"(...)                ; vararg extern 声明
declare i32 @"outb"(...)
```

- `external` linkage：符号导出，链接时与内核其余 `.o` 解析
- 三元生成 `ifexp.then/else/end` 块 + phi，与 if 语句同一套机制
- `CUInt8` 参数为 `i8`，比较前 `zext` 到 `i32` 后走 `icmp ult`
  ——C 里 `uint8_t` 提升为 `int` 是有符号比较，但取值域 0..255
  两者等价，无实际差异

## 已知妥协（诚实清单）

1. **~~`~` 没有原生支持~~**：已实现（`ast.Invert` → `xor v, -1`），
   pic.py 恢复原写法。
2. **外部函数是 vararg 声明**：`call i32 (...) @"inb"` 而不是真实的
   `i8 @inb(i16)`。cdecl 下调用约定一致、链接器按符号名解析，能用；
   但丢了原型检查/ABI 细节。修法：p2l 支持 `c.Extern` 声明带签名的
   外部函数（现在 `@c.Extern` 只管 linkage 不管签名）。
3. **实参类型**：`io.outb(0x21, mask1)` 里 `mask1` 是 `i8`，vararg
   位传的是 i8——C 原型会提升成 int。i386 vararg 栈槽都是 32 位，
   llc 会正确扩展，行为一致；严格说 IR 类型与 C ABI 提升规则有出入。
4. **volatile**：本文件没用 volatile 所以无影响；`c.Volatile[T]`
   后来已实现（直接访存加 volatile 标志），pit.c 的 `ticks` 这类
   需求现在可以表达——但经指针间接访问不携带 volatile。
5. **链接管线**：已实测 `llc-14` 的 `.o` 可直接进内核链接（见下），
   不需要 freestanding 特殊处理。**Makefile 已接入**：`src/**/*.py`
   自动 `p2l --root src → .ll → llc-14 → .o`，与同名 `.c` 共存时
   `.py` 优先（`.c` 保留作参考不参与编译）。

## 验证状态

- `python3 tools/p2l/main.py pic.py -o pic.ll` ✓ 编译通过，无警告
- **`make build` 直出**：`src/**/*.py` 自动 `.py → .ll → .o`，
  `pic.c`/`pic.py` 共存时 `.py` 优先，`myos.bin` 正常链入；
  QEMU 启动 + `echo`（IRQ1→pic_send_eoi 路径）验证通过
- `llc-14 -filetype=obj` ✓ 产出标准 i386 ELF `.o`，`nm` 可见
  `T pic_remap/pic_set_mask/pic_clear_mask/pic_send_eoi` 全局符号
- **内核链接实测**：`pic_p2l.o` 替换 `build/drivers/pic.o` 后
  `make build`（`ld -m elf_i386 -T linker.ld`）直接链进 `myos.bin`
  ——llc 输出与 gcc `-ffreestanding` 目标文件完全兼容，无需改链接脚本
- **QEMU 启动验证**：内核正常引导到 shell；连续两条 `echo` 命令成功
  ——每次按键都走 IRQ1 → `irq_handler` → `pic_send_eoi`，EOI 不生效
  第二个按键就会丢，说明 p2l 版 `pic_send_eoi`/`pic_set_mask`/
  `pic_clear_mask` 在真机中断路径上工作正常；`pic_remap` 在启动早期
  执行，能进 shell 说明它也正确

### 过程中发现并修复的 p2l bug

`pic_set_mask` 等函数以 `if` 之后的表达式语句结尾时，生成的汇合块
缺 `ret`：函数收尾检查的是 `entry.is_terminated`（分支后 entry 必然
已终止）而非**当前块**。已修 `parse/functiondef.py`：改为检查
`gen.builder.block.is_terminated`。这是真实内核代码才暴露的边界
case——之前所有示例函数尾部都是直线代码或显式 `return`。

## 这个试点没覆盖、但内核普遍需要的语法

struct/union、数组、多维数组、sizeof、typedef/enum、char* 字符串、
指针运算（`p+1`/`p++`）、函数指针、C 风格 for、switch、goto、
do-while、`++/--`、显式 cast、volatile、asm/intrinsic、
`#define` 函数式宏、`#if/#ifdef` 条件编译、全局聚合初始化器。
pit.c 已迁移（src/drivers/pit.py）；剩余试点门槛：tsc.c（asm）、string.c（char* 指针算术）。
