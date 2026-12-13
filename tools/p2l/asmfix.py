#!/usr/bin/env python3
# p2l 调试补丁：给 llc 汇编输出的函数 prologue 补上 def 行号。
#
# llc/PEI 生成的 prologue 指令（push ebp 等）没有 !dbg，行表在
# 函数入口处是 `.loc 1 0 0`（行 0 = 无行号）。gdb `break f` 停在
# 入口指令上时 `info line`/`next` 都失效——和 C 编译器不同，
# gcc 会把 prologue 标成函数行。
#
# 修法：每个函数的 `.loc F 0 0`（prologue 前）改写为其后
# `prologue_end` 的 `.loc F L C` 的行列——prologue 归属 def 行，
# prologue_end 边界语义不变。仅 -g 流水线使用。
#
# 用法: asmfix.py <in.s> [out.s]   （缺省 stdout）
import re
import sys

_LOC0 = re.compile(r'^(\s*)\.loc\s+(\d+)\s+0\s+0\s*(#.*)?$')
_LOC_PE = re.compile(
    r'^\s*\.loc\s+(\d+)\s+(\d+)\s+(\d+)\s+prologue_end\b')
MAX_GAP = 40


def patch(text: str) -> str:
    lines = text.splitlines(keepends=True)
    out = []
    i = 0
    while i < len(lines):
        m = _LOC0.match(lines[i].rstrip('\n'))
        if not m:
            out.append(lines[i])
            i += 1
            continue
        # 向后找同文件号的 prologue_end .loc；中间允许 prologue
        # 指令本体，但遇到任何其它 .loc / cfi_endproc / 新函数
        # 起始（.loc 0 0 或 .file）即放弃
        fnum = m.group(2)
        j = i + 1
        found = None
        while j < len(lines) and j - i <= MAX_GAP:
            s = lines[j].rstrip('\n')
            pe = _LOC_PE.match(s)
            if pe and pe.group(1) == fnum:
                found = pe
                break
            if '.loc' in s or '.cfi_endproc' in s or '.Lfunc_end' in s:
                break
            j += 1
        if found is None:
            out.append(lines[i])
            i += 1
            continue
        line, col = found.group(2), found.group(3)
        indent, comment = m.group(1), m.group(3) or ''
        out.append(f'{indent}.loc\t{fnum} {line} {col}'
                   f'\t\t# prologue -> def line {comment}'.rstrip()
                   + '\n')
        i += 1
    return ''.join(out)


def main() -> int:
    if len(sys.argv) < 2 or len(sys.argv) > 3:
        print(__doc__, file=sys.stderr)
        return 2
    src = sys.argv[1]
    dst = sys.argv[2] if len(sys.argv) == 3 else None
    text = open(src).read()
    fixed = patch(text)
    if dst is None:
        sys.stdout.write(fixed)
    else:
        with open(dst, 'w') as f:
            f.write(fixed)
    return 0


if __name__ == '__main__':
    sys.exit(main())
