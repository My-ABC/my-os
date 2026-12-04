# p2c — Python 到 C 转译器

p2c 把一个 Python 子集转译成 C。目标是快速审计：内核 C 代码先转成该子集，
再由 p2c 转回 C，往返 diff 可以暴露语义漂移和可疑构造。

## 用法

```bash
make p2c IN=tools/p2c/example/test.py OUT=build/test.c
```

不传 `OUT` 时生成结果输出到 stdout。

## 子语法

类型标注使用 `t.` 模块（见 `tools/p2c/include/t.py`）：

- `x: t.CInt32 = 1` — 带类型变量
- `def f() -> t.CInt32` — 返回类型
- `t.CInt32 | t.CPtr` — `int32_t*`（`|` 顺序遵循 C 声明规则）

宏定义使用 `c.Define`（见 `tools/p2c/include/c.py`）：

- `VERSION: c.Define = 42` — `#define VERSION 42`

其它 `import xxx` 会生成 `#include <xxx.h>`；`t` 和 `c` 是 p2c 内部模块，
不产生 include。

## 目录结构

- `tools/p2c/main.py` — CLI 入口（argparse）
- `tools/p2c/generator.py` — `GeneratorC(ast.NodeVisitor)` 脚手架
- `tools/p2c/parse/` — 按节点类型拆分的生成器（`functiondef.py`、`ctype.py` 等）
- `tools/p2c/include/` — 子语法规格（`t.py`、`c.py`）
- `tools/p2c/writer.py` — 缩进输出写入器
