# p2l — Python to LLVM IR transpiler

p2l translates a Python subset into LLVM IR (LLVM 14 syntax, assemble with
`llc-14`). The goal is fast auditing: kernel code is translated to the
subset, transpiled to IR, and the result can be inspected or linked
directly, skipping the C layer entirely.

## Usage

```bash
make p2l IN=x.py OUT=x.ll          # .py -> .ll
make p2l-exe IN=x.py OUT=x.elf     # -> ELF linked against libmyc.a (_start, MyOS ABI)
make blibc-game IN=x.py OUT=x.elf  # same + --include mini-libc/include (.pyi stubs)
make p2l-host IN=x.py OUT=x        # -> host binary via gcc -m32 -no-pie + glibc
```

`p2l-exe`/`blibc-game` run the full pipeline: p2l → `llc-14` →
`ld -m elf_i386 -nostdlib -e _start` linked against `build/libmyc.a`
(crt0 calls `main`). Without `OUT`, the ELF goes to `build/p2l.elf` /
`build/<stem>.elf`. `blibc-game` adds `--include mini-libc/include` so
mini-libc `.pyi` stubs give typed extern declarations for user-space
games (e.g. `mini-libc/examples/guess_number.py`).

`p2l-host` links against the host glibc instead of libmyc.a — the only
way to actually *run* p2l output on Linux, since the `int 0x80` MyOS
ABI does not exist there. Needs `gcc-multilib`.

`P2L_DEBUG=-g` emits DWARF v4 (statement-level lines; `break file.py:N`
works in gdb, including for p2l objects inside `myos.bin`).

## Integration

- **Kernel**: `src/**/*.py` compiles into `myos.bin` through the normal
  kernel build (`--root src --include include`); the `.py` pattern rule
  precedes `.c`, so same-name pairs pick p2l. `include/**/*.pyi` stubs
  mirror the `.h` contracts.
- **mini-libc**: migrated `.py` files build into `libmyc.a`
  (`--root mini-libc/src --include mini-libc/include`). Migrated `.c`
  originals live in `oldc.tar.gz` under `oldc/<orig path>`; their `.h`
  stay in place while C consumers remain.
- **`.pyi` stubs**: give real signatures for `from`-imported names and
  act as the export contract paired with a same-name `.py`. A same-name
  `.pyi`'s `c.Define` macros merge into the `.py` compile (stub first,
  `.py` wins) — macros live once in the stub. `.pyi`/`.h` macro values
  must be kept in sync by hand. Use `if t.TYPE_CHECKING:` blocks in
  `.py` files to declare merged macros for Pylance (p2l skips the block).
- **External modules**: `import stdio`-style modules with no `.py`/`.pyi`
  strip the prefix and emit vararg extern declarations — the escape
  hatch until a module migrates.

The authoritative language reference is `tools/p2l/tips.md`; the
regression corpus is `tools/p2l/example/test.py`.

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
- `tools/p2l/build.py` — import-closure multi-module build → ELF
- `tools/p2l/generator.py` — `GeneratorLLVM(ast.NodeVisitor)` scaffold
- `tools/p2l/parse/` — per-node generators (`expr`, `assign`, `declare`,
  `functiondef`, `for_`, `while_`, `match_`, `import_`/`importfrom`,
  `litmark`, `ctype`, `dbg`, …)
- `tools/p2l/include/` — sub-syntax specs (`t.py`, `c.py`)
- `tools/p2l/tips.md` — authoritative language reference
- `tools/p2l/writer.py` — indented output writer (kept as a utility)
