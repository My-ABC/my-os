# python version >= 3.12
import sys
import os
if sys.version_info < (3, 12):
    raise RuntimeError("Python version must be >= 3.12")
import ast
import argparse
from generator import GeneratorLLVM
from parse import litmark


def main():
    parser = argparse.ArgumentParser(
            prog='p2l',
            description='python to LLVM IR transpiler',
            epilog='Example: python main.py example.py -o example.ll')

    parser.add_argument('python_file', help='Path to the Python file to convert')
    parser.add_argument('-o', '--output', help='Output file path')
    parser.add_argument('--root', help='Project root for absolute imports '
                        '(default: the input file\'s directory)')
    parser.add_argument('--include', action='append', default=[],
                        metavar='DIR',
                        help='Extra .pyi stub search dir (repeatable; '
                             'mirrors C include/ — stubs only, .py always wins)')
    parser.add_argument('-g', '--debug', action='store_true',
                        help='emit DWARF debug info (for gdb)')

    args = parser.parse_args()
    python_file_path = args.python_file
    output_file_path = args.output

    try:
        with open(python_file_path, "r") as f:
            source_code = f.read()
        tree = ast.parse(source_code)
        litmark.mark(tree, source_code)
        generator = GeneratorLLVM()
        generator.src_dir = os.path.dirname(os.path.abspath(python_file_path))
        generator.root_dir = os.path.abspath(args.root) if args.root else ''
        generator.stub_dirs = [os.path.abspath(d) for d in args.include]
        generator.cur_file = os.path.abspath(python_file_path)
        generator.debug = args.debug
        generator.visit(tree)
        generated_code = generator.get()

        if output_file_path is not None:
            try:
                with open(output_file_path, "w") as f:
                    f.write(generated_code)
            except FileNotFoundError:
                print(f"Output file path not found: {output_file_path}")
                sys.exit(1)
            except Exception as e:
                print(f"Error writing to {output_file_path}: {e}")
                sys.exit(1)
        else:
            print(generated_code)

    except FileNotFoundError:
        print(f"File not found: {python_file_path}")
        sys.exit(1)
    except Exception as e:
        print(f"Error parsing {python_file_path}: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()