import t, c
import console # type: ignore
import stdio # type: ignore

def main() -> t.CInt32:
    console.con_screen_preserve(0)
    console.con_clear()
    stdio.printf("P2L FULLSCREEN FRAME")
    return 0
