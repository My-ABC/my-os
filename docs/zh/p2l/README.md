# p2l — Python 到 LLVM IR 转译器

p2l 把一个 Python 子集转译成 LLVM IR（LLVM 14 语法，用 `llc-14` 汇编）。
目标是快速审计：内核代码先转成该子集，再由 p2l 转成 IR，可以直接检查
或链接，完全跳过 C 层。

## 用法

```bash
make p2l IN=tools/p2l/example/test.py OUT=build/test.ll      # .py -> .ll
make p2l-exe IN=tools/p2l/example/test.py OUT=build/test.elf # -> 链接 ELF
```

`p2l-exe` 跑完整流水线：p2l → `llc-14` → `ld -m elf_i386`，
链接 `build/libmyc.a`，入口 `_start`（crt0 调 `main`）。
不传 `OUT` 时 IR 输出到 stdout / ELF 输出到 `build/p2l.elf`。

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
- `tools/p2l/generator.py` — `GeneratorLLVM(ast.NodeVisitor)` 脚手架
- `tools/p2l/parse/` — 按节点类型拆分的生成器（`expr.py`、`ctype.py` 等）
- `tools/p2l/include/` — 子语法规格（`t.py`、`c.py`）
- `tools/p2l/writer.py` — 缩进输出写入器（保留为工具库）
