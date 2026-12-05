import t, c
import stdio

def main() -> t.CInt32:
    x: t.CInt32

    c.setecho(0)
    stdio.printf("hidden input: ")
    stdio.scanf("%d", c.byref(x))
    c.setecho(1)
    stdio.printf("got %d", x)
    return 0
