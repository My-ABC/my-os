# p2c — Python to LLVM IR transpiler

p2c translates a Python subset into LLVM IR (LLVM 14 syntax, assemble with
`llc-14`). The goal is fast auditing: kernel code is translated to the
subset, transpiled to IR, and the result can be inspected or linked
directly, skipping the C layer entirely.

## Usage

```bash
make p2c IN=tools/p2c/example/test.py OUT=build/test.ll   # .py -> .ll
make p2c-exe IN=tools/p2c/example/test.py OUT=build/test.elf  # -> linked ELF
```

`p2c-exe` runs the full pipeline: p2c → `llc-14` → `ld -m elf_i386`
linked against `build/libmyc.a` with entry `_start` (crt0 calls `main`).
Without `OUT`, the IR goes to stdout / the ELF goes to `build/p2c.elf`.

## Sub-syntax

Type annotations use the `t.` module (see `tools/p2c/include/t.py`):

- `x: t.CInt32 = 1` — typed variable (`alloca` in functions, `global` at module level)
- `def f() -> t.CInt32` — return type
- `t.CInt32 | t.CPtr` — pointer types (`t.CPtr` may repeat for `**`)

Macro definitions use `c.Define` (see `tools/p2c/include/c.py`):

- `VERSION: c.Define = 42` — integer constant usable anywhere a literal is

`import xxx` records the module for call-prefix stripping (`stdio.printf`
→ `printf`); there are no `#include`s in IR — unknown callees are
auto-declared as `declare i32 @name(...)` (vararg, i386 cdecl).

Pointer helpers from `c.py`:

- `c.byref(x)` — address-of, only as a call argument
- `c.getadr(x)` — address-of, any expression position
- `c.getval(p)` — dereference
- `p[i]` — subscript
- `with c.scope():` — transparent block (no IR-level scope)

## Layout

- `tools/p2c/main.py` — CLI entry (argparse)
- `tools/p2c/generator.py` — `GeneratorLLVM(ast.NodeVisitor)` scaffold
- `tools/p2c/parse/` — per-node generators (`expr.py`, `ctype.py`, ...)
- `tools/p2c/include/` — sub-syntax specs (`t.py`, `c.py`)
- `tools/p2c/writer.py` — indented output writer (kept as a utility)
