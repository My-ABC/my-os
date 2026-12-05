/* SPDX-License-Identifier: MIT */
#include <console.h>
#include <sys/syscall.h>

int con_getchar(void) {
    int c = (int)syscall0(SYS_IO, IO_GETCHAR);
    return c > 0 ? c : -1;
}

void con_clear(void) {
    syscall0(SYS_IO, IO_CLEAR);
}

int con_cursor_get(uint16_t *row, uint16_t *col) {
    if (row == 0 || col == 0) return -1;
    uint32_t rc = syscall0(SYS_IO, IO_CURSOR_GET);
    *row = (uint16_t)(rc >> 16);
    *col = (uint16_t)(rc & 0xFFFF);
    return 0;
}

int con_cursor_set(uint16_t row, uint16_t col) {
    return syscall2(SYS_IO, IO_CURSOR_SET, row, col) == 0 ? 0 : -1;
}

int con_cursor_hide(void) {
    return syscall0(SYS_IO, IO_CURSOR_HIDE) == 0 ? 0 : -1;
}

int con_cursor_show(void) {
    return syscall0(SYS_IO, IO_CURSOR_SHOW) == 0 ? 0 : -1;
}

int con_size(uint16_t *rows, uint16_t *cols) {
    if (rows == 0 || cols == 0) return -1;
    uint32_t rc = syscall0(SYS_IO, IO_CONSOLE_INFO);
    *rows = (uint16_t)(rc >> 16);
    *cols = (uint16_t)(rc & 0xFFFF);
    return 0;
}

/* Snapshot/restore the current virtual terminal's screen (pixels under
 * VBE, the visible 80x25 cell window plus cursor in text mode). The
 * kernel keeps the snapshot per-vt and refreshes it automatically
 * whenever a process is granted the foreground, so a shell only needs
 * con_restore_screen() when it regains the console. */
int con_save_screen(void) {
    return syscall0(SYS_IO, IO_SCREEN_SAVE) == 0 ? 0 : -1;
}

int con_restore_screen(void) {
    return syscall0(SYS_IO, IO_SCREEN_RESTORE) == 0 ? 0 : -1;
}

/* Toggle line-input echo for this process (IO_READ / scanf / fgets).
 * on=0 gives vim-like raw input: typed characters are not echoed.
 * The flag is per-process and defaults to on. */
int con_echo(int on) {
    return syscall2(SYS_IO, IO_ECHO_SET, (uint32_t)on, 0U) == 0 ? 0 : -1;
}

/* Screen-preserve flag for this process. on=1 (default): on exit the
 * final frame stays on the vt — normal for printf-style programs.
 * on=0: the kernel restores the screen snapshot taken when the
 * process took the foreground, rolling the display back for
 * fullscreen apps (games, editors). */
int con_screen_preserve(int on) {
    return syscall2(SYS_IO, IO_SCREEN_PRESERVE, (uint32_t)on, 0U) == 0
               ? 0 : -1;
}
