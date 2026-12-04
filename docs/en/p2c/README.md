# p2c — Python to C transpiler

p2c translates a Python subset into C. The goal is fast auditing: kernel C
code is translated to the subset, transpiled back to C, and the round-trip
diff highlights semantic drift and suspicious constructs.

## Usage

```bash
make p2c IN=tools/p2c/example/test.py OUT=build/test.c
```

Without `OUT`, generated C goes to stdout.

## Sub-syntax

Type annotations use the `t.` module (see `tools/p2c/include/t.py`):

- `x: t.CInt32 = 1` — typed variable
- `def f() -> t.CInt32` — return type
- `t.CInt32 | t.CPtr` — `int32_t*` (`|` order follows C declaration rules)

Macro definitions use `c.Define` (see `tools/p2c/include/c.py`):

- `VERSION: c.Define = 42` — `#define VERSION 42`

Other `import xxx` statements emit `#include <xxx.h>`; `t` and `c` are
p2c-internal and produce no include.

## Layout

- `tools/p2c/main.py` — CLI entry (argparse)
- `tools/p2c/generator.py` — `GeneratorC(ast.NodeVisitor)` scaffold
- `tools/p2c/parse/` — per-node generators (`functiondef.py`, `ctype.py`, ...)
- `tools/p2c/include/` — sub-syntax specs (`t.py`, `c.py`)
- `tools/p2c/writer.py` — indented output writer
