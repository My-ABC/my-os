# python version >= 3.12
import sys
if sys.version_info < (3, 12):
    raise RuntimeError("Python version must be >= 3.12")
import ast

def main():
    if len(sys.argv) < 2:
        print("Usage: python main.py <path_to_python_file>")
        sys.exit(1)
    python_file_path = sys.argv[1]
    try:
        with open(python_file_path, "r") as f:
            source_code = f.read()
        tree = ast.parse(source_code)
        print(ast.dump(tree, indent=2))
    except FileNotFoundError:
        print(f"File not found: {python_file_path}")
        sys.exit(1)
    except Exception as e:
        print(f"Error parsing {python_file_path}: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()