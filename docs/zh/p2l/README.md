# p2l — Python 到 LLVM IR 转译器

p2l 把一个 Python 子集转译成 LLVM IR（LLVM 14 语法，用 `llc-14` 汇编）。
目标是快速审计：内核代码先转成该子集，再由 p2l 转成 IR，可以直接检查
或链接，完全跳过 C 层。

## 用法

```bash
make p2l IN=x.py OUT=x.ll          # .py -> .ll
make p2l-exe IN=x.py OUT=x.elf     # -> 链接 libmyc.a 的 ELF（_start，MyOS ABI）
make blibc-game IN=x.py OUT=x.elf  # 同上 + --include mini-libc/include（.pyi 存根）
make p2l-host IN=x.py OUT=x        # -> 经 gcc -m32 -no-pie + glibc 的宿主机可执行
```

`p2l-exe`/`blibc-game` 跑完整流水线：p2l → `llc-14` →
`ld -m elf_i386 -nostdlib -e _start`，链接 `build/libmyc.a`
（crt0 调 `main`）。不传 `OUT` 时 ELF 输出到 `build/p2l.elf` /
`build/<文件名>.elf`。`blibc-game` 额外加 `--include mini-libc/include`，
让 mini-libc `.pyi` 存根为用户态游戏提供类型化 extern 声明
（如 `mini-libc/examples/guess_number.py`）。

`p2l-host` 改为链接宿主机 glibc 而非 libmyc.a——这是让 p2l 产物
真正能在 Linux 上运行的唯一途径（`int 0x80` 的 MyOS ABI 在宿主机
不存在）。需要 `gcc-multilib`。

`P2L_DEBUG=-g` 生成 DWARF v4（语句级行号；gdb 里 `break file.py:N`
可用，包括编进 `myos.bin` 的 p2l 目标文件）。

## 集成

- **内核**：`src/**/*.py` 经正常内核构建编进 `myos.bin`
  （`--root src --include include`）；`.py` 模式规则排在 `.c`
  之前，同名并存时选 p2l。`include/**/*.pyi` 存根镜像 `.h` 契约。
- **mini-libc**：已迁移的 `.py` 编进 `libmyc.a`
  （`--root mini-libc/src --include mini-libc/include`）。已迁移
  `.c` 原件存档在 `oldc.tar.gz` 的 `oldc/<原路径>` 下；其 `.h`
  在仍有 C 消费者时保留原位。
- **`.pyi` 存根**：为 `from` 导入的名字提供真实签名，并作为与同名
  `.py` 配对时的导出契约。同名 `.pyi` 的 `c.Define` 宏会并入 `.py`
  编译（存根先载、`.py` 优先）——宏只在存根里写一份。`.pyi`/`.h`
  的宏值需人工保持同步。在 `.py` 里用 `if t.TYPE_CHECKING:` 块
  声明合并宏供 Pylance 识别（p2l 转译期跳过该块）。
- **外部模块**：没有 `.py`/`.pyi` 的 `import stdio` 这类模块会剥前缀
  并生成 vararg extern 声明——模块迁移完成前的逃生通道。

权威语言参考是 `tools/p2l/tips.md`；回归语料是
`tools/p2l/example/test.py`。

## 子语法

类型标注使用 `t.` 模块（见 `tools/p2l/include/t.py`）：

- `x: t.CInt32 = 1` — 带类型变量（函数内 `alloca`，模块级 `global`）
- `def f() -> t.CInt32` — 返回类型
- `t.CInt32 | t.CPtr` — 指针类型（`t.CPtr` 可重复表示 `**`）

宏定义使用 `c.Define`（见 `tools/p2l/include/c.py`）：

- `VERSION: c.Define = 42` — 整型常量，任何字面量位置可用

`import xxx` 只用于调用时剥离模块前缀（`stdio.printf` → `printf`）；
IR 没有 `#include`——未知被调函数自动声明为
`declare i32 @name(...)`（vararg，i386 cdecl 约定）。

`c.py` 的指针辅助：

- `c.byref(x)` — 取地址，仅限函数调用实参位置
- `c.getadr(x)` — 取地址，任意表达式位置
- `c.getval(p)` — 解引用
- `p[i]` — 下标
- `with c.scope():` — 透明块（IR 层面无块作用域）

库函数就是普通的 `mod.fn(...)` 调用——例如 `import console` +
`console.con_echo(0)` 切换 `IO_READ` 行回显，
`console.con_screen_preserve(0)` 让内核在退出时恢复接管前的屏幕
快照（全屏程序用；见 mini-libc `console.h`）。

## 目录结构

- `tools/p2l/main.py` — CLI 入口（argparse）
- `tools/p2l/build.py` — 按导入闭包的多模块构建 → ELF
- `tools/p2l/generator.py` — `GeneratorLLVM(ast.NodeVisitor)` 脚手架
- `tools/p2l/parse/` — 按节点类型拆分的生成器（`expr`、`assign`、
  `declare`、`functiondef`、`for_`、`while_`、`match_`、
  `import_`/`importfrom`、`litmark`、`ctype`、`dbg` 等）
- `tools/p2l/include/` — 子语法规格（`t.py`、`c.py`）
- `tools/p2l/tips.md` — 权威语言参考
- `tools/p2l/writer.py` — 缩进输出写入器（保留为工具库）
