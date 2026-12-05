/* SPDX-License-Identifier: MIT */
#ifndef _MINI_LIBC_CONSOLE_H
#define _MINI_LIBC_CONSOLE_H

#include <stdint.h>

/* mini-libc console primitives over the SYS_IO ABI — the building
 * blocks for interactive line editing (cursor movement, raw key
 * input, screen clear). stdio's getchar/putchar sit on top of the
 * same ops; use these when you need cursor control. */

/* blocking key read; returns the byte or -1 when a signal aborted
 * the wait (check errno/signal disposition) */
int con_getchar(void);

/* clear the text screen and home the cursor */
void con_clear(void);

/* current cursor cell; returns 0 or <0 */
int con_cursor_get(uint16_t *row, uint16_t *col);

/* move the cursor to (row, col) */
int con_cursor_set(uint16_t row, uint16_t col);

/* hide/show the cursor. Works in both VGA text mode (CRTC disable bit)
 * and VBE mode (stops cursor drawing/blinking). Games and full-screen
 * UIs typically hide it for the duration of play. */
int con_cursor_hide(void);
int con_cursor_show(void);

/* console size in character cells; returns 0 or <0 */
int con_size(uint16_t *rows, uint16_t *cols);

/* save/restore the vt screen snapshot kept by the kernel; restore
 * returns -1 when no snapshot exists for this terminal. */
int con_save_screen(void);
int con_restore_screen(void);

/* toggle line-input echo for this process (scanf/fgets/read(0)).
 * on=0 gives vim-like raw input — typed characters are not echoed.
 * Per-process flag, defaults to on. Returns 0 or <0. */
int con_echo(int on);

/* screen-preserve flag for this process. on=1 (default): the final
 * frame stays visible after exit — right for printf-style programs.
 * on=0: the kernel restores the pre-takeover screen snapshot on
 * exit — right for fullscreen apps (games, editors). */
int con_screen_preserve(int on);

#endif /* _MINI_LIBC_CONSOLE_H */
