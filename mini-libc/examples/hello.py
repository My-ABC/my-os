import t, c
import stdio # type: ignore

def main(argc: t.CInt32, argv: t.CPtr[t.CCharPtr]) -> t.CInt32:
    stdio.printf("mini-libc hello from Ring 3 (via p2l)\n")
    stdio.printf("argc=%d argv0=%s\n", argc, argv[0])
    return 0
