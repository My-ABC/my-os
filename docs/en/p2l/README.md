# p2l — Python to LLVM IR transpiler

p2l translates a Python subset into LLVM IR (LLVM 14 syntax, assemble with
`llc-14`). The goal is fast auditing: kernel code is translated to the
subset, transpiled to IR, and the result can be inspected or linked
directly, skipping the C layer entirely.

## Usage

```bash
make p2l IN=tools/p2l/example/test.py OUT=build/test.ll   # .py -> .ll
make p2l-exe IN=tools/p2l/example/test.py OUT=build/test.elf  # -> linked ELF
```

`p2l-exe` runs the full pipeline: p2l → `llc-14` → `ld -m elf_i386`
linked against `build/libmyc.a` with entry `_start` (crt0 calls `main`).
Without `OUT`, the IR goes to stdout / the ELF goes to `build/p2l.elf`.

## Sub-syntax

Type annotations use the `t.` module (see `tools/p2l/include/t.py`):

- `x: t.CInt32 = 1` — typed variable (`alloca` in functions, `global` at module level)
- `def f() -> t.CInt32` — return type
- `t.CInt32 | t.CPtr` — pointer types (`t.CPtr` may repeat for `**`)

Macro definitions use `c.Define` (see `tools/p2l/include/c.py`):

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

Library calls are ordinary `mod.fn(...)` — e.g. `import console` +
`console.con_echo(0)` toggles `IO_READ` line echo, and
`console.con_screen_preserve(0)` makes the kernel restore the
pre-takeover screen snapshot on exit (fullscreen apps; see mini-libc
`console.h`).

## Layout

- `tools/p2l/main.py` — CLI entry (argparse)
- `tools/p2l/generator.py` — `GeneratorLLVM(ast.NodeVisitor)` scaffold
- `tools/p2l/parse/` — per-node generators (`expr.py`, `ctype.py`, ...)
- `tools/p2l/include/` — sub-syntax specs (`t.py`, `c.py`)
- `tools/p2l/writer.py` — indented output writer (kept as a utility)
