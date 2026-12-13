# python version >= 3.12
# p2l 项目构建驱动：入口 .py -> 依赖闭包 -> 每个模块 .ll -> .o -> 链接 ELF
#
# 用法:
#   python3 tools/p2l/build.py main.py -o app.elf [--lib libmyc.a]
#   python3 tools/p2l/build.py a/main.py -o build/app.elf --workdir build/p2l-app
#
# 依赖收集复用转译器自身的模块解析（gen.deps）：import / from / 相对导入
# / star-import 解析到的本地 .py 都会被编译并链接；stdio、t、c 等外部
# 模块不产生目标文件。
import sys
import os
import ast
import argparse
import shutil
import subprocess

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from generator import GeneratorLLVM   # noqa: E402
from parse import litmark             # noqa: E402

REPO_ROOT = os.path.abspath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), '..', '..'))
DEFAULT_LIB = os.path.join(REPO_ROOT, 'build', 'libmyc.a')
LLC = 'llc-14'
LD = shutil.which('i686-elf-ld') or 'ld'


def transpile(path: str, root_dir: str,
              debug: bool = False) -> tuple[str, set[str]]:
    # 单文件 .py -> LLVM IR 源码；返回 (ll, 依赖文件集合)
    with open(path) as f:
        src = f.read()
    tree = ast.parse(src, filename=path)
    litmark.mark(tree, src)
    gen = GeneratorLLVM()
    gen.src_dir = os.path.dirname(os.path.abspath(path))
    gen.root_dir = root_dir
    gen.cur_file = os.path.abspath(path)
    gen.debug = debug
    gen.visit(tree)
    return gen.get(), gen.deps


def run(cmd: list[str]) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.stderr.write(r.stderr)
        raise SystemExit(f'command failed: {" ".join(cmd)}')


def main() -> None:
    ap = argparse.ArgumentParser(
        prog='p2l-build',
        description='p2l multi-file project builder (.py -> .elf)')
    ap.add_argument('entry', help='entry .py file (provides main)')
    ap.add_argument('-o', '--output', required=True, help='output ELF path')
    ap.add_argument('--lib', default=DEFAULT_LIB,
                    help=f'C library archive (default: {DEFAULT_LIB})')
    ap.add_argument('--no-libc', action='store_true',
                    help='do not link the C library archive')
    ap.add_argument('--workdir', default=None,
                    help='intermediate .ll/.o directory '
                         '(default: <outdir>/p2l-build)')
    ap.add_argument('-g', '--debug', action='store_true',
                    help='emit DWARF debug info into objects')
    args = ap.parse_args()

    entry = os.path.abspath(args.entry)
    if not os.path.isfile(entry):
        raise SystemExit(f'entry not found: {entry}')
    out = os.path.abspath(args.output)
    root_dir = os.path.dirname(entry)
    workdir = os.path.abspath(args.workdir) if args.workdir else \
        os.path.join(os.path.dirname(out), 'p2l-build')

    # ---- 依赖闭包：BFS，每个文件只转译一次，顺带收集其 deps ----
    seen: set[str] = set()
    queue = [os.path.realpath(entry)]
    sources: list[str] = []
    while queue:
        f = queue.pop(0)
        real = os.path.realpath(f)
        if real in seen:
            continue
        seen.add(real)
        try:
            ll, deps = transpile(real, root_dir, args.debug)
        except Exception as e:
            raise SystemExit(f'{real}: {e}')
        sources.append((real, ll))
        for d in sorted(deps):
            if d not in seen:
                queue.append(d)

    if args.no_libc:
        libs: list[str] = []
    else:
        if not os.path.isfile(args.lib):
            raise SystemExit(
                f'library not found: {args.lib}\n'
                f'(run `make libmyc` first, or pass --lib/--no-libc)')
        libs = [os.path.abspath(args.lib)]

    # ---- .ll -> .o ----
    os.makedirs(workdir, exist_ok=True)
    objects: list[str] = []
    for real, ll in sources:
        rel = os.path.relpath(real, root_dir)
        stem = os.path.splitext(rel)[0]
        ll_path = os.path.join(workdir, stem + '.ll')
        o_path = os.path.join(workdir, stem + '.o')
        os.makedirs(os.path.dirname(ll_path), exist_ok=True)
        with open(ll_path, 'w') as f:
            f.write(ll)
        # -g 时：llc 出 .s -> asmfix.py 把函数序言的 line-0 行号改成
        # def 行 -> llvm-mc 组装。frame-pointer 让 gdb 能识别 prologue。
        # 非 debug 仍走 -filetype=obj 直出。
        llc_args = [LLC]
        if args.debug:
            s_path = os.path.splitext(o_path)[0] + '.s'
            fix_path = os.path.splitext(o_path)[0] + '.fix.s'
            llc_args += ['-filetype=asm', '-frame-pointer=all',
                         '-o', s_path, ll_path]
            run(llc_args)
            run(['python3', os.path.join(
                os.path.dirname(os.path.abspath(__file__)), 'asmfix.py'),
                s_path, fix_path])
            run(['llvm-mc', '-triple=i386', '-filetype=obj',
                 '-o', o_path, fix_path])
        else:
            llc_args += ['-filetype=obj', '-o', o_path, ll_path]
            run(llc_args)
        objects.append(o_path)
        print(f'p2l: {rel}')

    # ---- 链接：入口目标文件放最前，其余按路径排序 ----
    entry_obj = objects[0]
    rest = sorted(objects[1:])
    os.makedirs(os.path.dirname(out), exist_ok=True)
    run([LD, '-m', 'elf_i386', '-nostdlib', '-e', '_start',
         '-o', out, entry_obj] + rest + libs)
    print(f'p2l: {len(sources)} file(s) -> {out}')


if __name__ == '__main__':
    main()
