import t, c
import console # type: ignore
import stdio # type: ignore

def main() -> t.CInt32:
    x: t.CInt32

    console.con_echo(0)
    stdio.printf("hidden input: ")
    stdio.scanf("%d", c.byref(x))
    console.con_echo(1)
    stdio.printf("got %d", x)
    return 0
