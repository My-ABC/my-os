/* SPDX-License-Identifier: MIT */
#include <stdio.h>
#include <unistd.h>

static int fails;
#define CHK(c, n) do { if (c) printf("ok %s\n", n); \
    else { printf("FAIL %s\n", n); fails++; } } while (0)

int main(void) {
    /* ANSI SGR passes through to the console; the kernel turns it
     * into real colors (verified on screen, COM3 keeps raw bytes) */
    printf("Normal text.\n");
    fprintf(stderr, "Buffered-less error text.\n");
    printf("\033[31mThis text is RED.\033[0m\n");

    /* Ordering contract: stderr must reach COM3 in call order and
     * must not be trapped behind stdout's buffer. The runner checks
     * the marker sequence on the COM3 stream. */
    printf("O1-out\n");
    fprintf(stderr, "O2-err\n");
    fputs("O3-out\n", stdout);
    fwrite("O4-out\n", 1, 7, stdout);
    fprintf(stdout, "O5-%s\n", "out");
    write(1, "O6-out\n", 7);
    write(2, "O7-err\n", 7);
    fprintf(stderr, "O8-%s\n", "err");

    CHK(fprintf(stderr, "ret-fprintf\n") > 0, "fprintf-stderr-ret");
    CHK(fwrite("ret-fwrite\n", 1, 11, stderr) == 11, "fwrite-stderr-ret");
    CHK(fputs("ret-fputs\n", stderr) == 10, "fputs-stderr-ret");
    CHK(fputc('x', stderr) == 'x', "fputc-stderr-ret");
    CHK(write(2, "", 0) == 0, "write2-empty");
    fflush(stderr);
    fflush(NULL);

    printf("DONE-stderr fails=%d\n", fails);
    return fails;
}
