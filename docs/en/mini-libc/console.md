# `console.h` — console primitives over `SYS_IO`

Low-level building blocks for interactive line editing: blocking
key reads, screen clear, and cursor control. `stdio`'s
`getchar`/`putchar` sit on top of the same ops; use these when you
need cursor control or raw key input.

## `int con_getchar(void)`

- **Parameters**: none.
- **Returns**: the next key byte, or `-1` when a signal aborted the
  wait (check `errno`/signal disposition).
- **Details**: Blocks until a key arrives. Returns the raw kernel
  byte — control bytes like `0x03` (Ctrl+C marker) are passed
  through; map them yourself if needed.

## `void con_clear(void)`

- **Parameters**: none.
- **Returns**: nothing.
- **Details**: Clears the text screen and homes the cursor via
  `SYS_IO/IO_CLEAR`.

## `int con_cursor_get(uint16_t *row, uint16_t *col)`

- **Parameters**: `row`, `col` — out-params receiving the cursor
  cell (character coordinates).
- **Returns**: `0` on success, `<0` on error.
- **Details**: Wraps `IO_CURSOR_GET`. Note: under QEMU the emulated
  VGA text cursor readback can be unreliable — validate the values
  defensively.

## `int con_cursor_set(uint16_t row, uint16_t col)`

- **Parameters**: `row`, `col` — target cell.
- **Returns**: `0` on success, `<0` on error.
- **Details**: Wraps `IO_CURSOR_SET`; coordinates are in character
  cells, not pixels.

## `int con_cursor_hide(void)` / `int con_cursor_show(void)`

- **Parameters**: none.
- **Returns**: `0` on success, `<0` on error.
- **Details**: Wraps `IO_CURSOR_HIDE`/`IO_CURSOR_SHOW`. In VGA text
  mode this toggles the CRTC cursor-disable bit (the BIOS cursor shape
  is preserved); in VBE mode it stops/starts cursor drawing and
  blinking. Per-terminal state — hiding on one vt does not affect
  others. Typical use: games and full-screen UIs hide the cursor for
  the duration of play.

## `int con_size(uint16_t *rows, uint16_t *cols)`

- **Parameters**: `rows`, `cols` — out-params receiving the console
  dimensions in character cells.
- **Returns**: `0` on success, `<0` on error.
- **Details**: Wraps `IO_CONSOLE_INFO`.

## `int con_save_screen(void)` / `int con_restore_screen(void)`

- **Parameters**: none.
- **Returns**: `0` on success, `<0` on error (`con_restore_screen`
  returns `<0` when no snapshot exists for this terminal).
- **Details**: Wrap `IO_SCREEN_SAVE`/`IO_SCREEN_RESTORE`. The kernel
  keeps a per-vt snapshot of the visible screen — framebuffer pixels
  under VBE, the 80x25 cell window plus cursor and scroll offset in
  text mode — and refreshes it automatically whenever a process is
  granted the vt foreground (`PROC_EXEC`, `PROC_SET_FG`,
  `PROC_RUN_DEMO`, `PROC_RUN_USERCODE`).

## `int con_echo(int on)`

- **Parameters**: `on` — 1 enables echo (default), 0 suppresses it.
- **Returns**: `0` on success, `<0` on error.
- **Details**: Wraps `IO_ECHO_SET`. Per-process flag controlling
  whether `IO_READ` (and therefore `scanf`/`fgets`/`read(0)`)
  echoes typed characters. 0 gives vim-like raw input for password
  prompts and game controls.

## `int con_screen_preserve(int on)`

- **Parameters**: `on` — 1 preserves (default), 0 restores.
- **Returns**: `0` on success, `<0` on error.
- **Details**: Wraps `IO_SCREEN_PRESERVE`. Per-process flag
  consulted by the kernel when the process exits while owning its
  vt foreground. 1 (default) leaves the final frame on screen —
  right for printf-style programs. 0 makes the kernel restore the
  vt snapshot taken at foreground handoff — right for fullscreen
  apps (games, editors) that redraw the whole display. The shell
  no longer restores screens itself; this flag is the single
  mechanism.
