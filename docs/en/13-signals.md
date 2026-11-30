# 13 — Signals

MyOS implements a basic signal mechanism for Ring 3 processes.
Signal numbers are defined in `include/os/signal.h`.

## Signal numbers

Four signals are implemented so far; other numbers in the 1–31
range are reserved:

| Number | Name | Default action |
|--------|------|----------------|
| 2 | `SIGINT` | terminate (sent by Ctrl+C) |
| 9 | `SIGKILL` | terminate, cannot be caught or blocked |
| 18 | `SIGCONT` | ignore (sent by `ring3_set_foreground` when a process regains the vt foreground — fullscreen apps use it to trigger a full redraw after the shell restored its screen snapshot) |
| 20 | `SIGTSTP` | background: release the vt foreground slot (sent by Ctrl+Z) |

`NSIG` is 32 so the pending/blocked bitmasks and handler table have
room to grow. `SIG_DFL` (0) selects the default action and `SIG_IGN`
(1) ignores the signal. `SIGKILL` is uncatchable
(`SIG_UNCATCHABLE`); `SIGCONT` is the only ignore-by-default signal.

## Per-process state

Each `struct ring3_process` carries:

- `sig_pending` — bitmask of signals sent but not yet acted on
- `sig_blocked` — bitmask of blocked signals; a delivered signal is
  blocked for the duration of its handler (no syscall modifies it yet)
- `sig_handler[NSIG]` — disposition per signal: `SIG_DFL`, `SIG_IGN`,
  or a user-space handler address
- `sig_active` / `sig_saved_frame` — the signal whose handler is
  currently running and the interrupted `irq_frame` it resumes into

State is reset every time a process slot is scheduled.

## Delivery

Delivery is poll-based at safe points rather than interrupt-driven:

- `ring3_signal_scan()` runs on every PIT tick (IRQ0) inside
  `ring3_timer_switch`. A process with a fatal, unblocked, pending
  signal is marked `DEAD`; the normal context-switch path then reaps
  it. The currently running process is only marked when the
  interrupted frame is a user frame — a kernel frame means it is
  inside a syscall.
- `IO_READ`/`IO_GETCHAR` use signal-aware wait loops that poll
  `ring3_signal_pending_fatal()` and
  `ring3_signal_deliver_current()`, so a process blocked on keyboard
  input is interrupted promptly. Fatal termination reuses the
  `PROC_EXIT` saved-kernel-frame mechanism.

Disposition handling in `sig_actionable()`:

- `SIG_IGN` → the pending bit is cleared.
- `SIG_DFL` on `SIGTSTP` → `ring3_foreground_release()` hands the vt
  foreground slot back to the process's parent (the shell), so the
  process keeps running in the background; the pending bit is cleared.
  A custom `SIGTSTP` handler overrides this and is responsible for
  its own disposition.
- `SIG_DFL` on a fatal signal → the process is terminated.
- `SIG_DFL` on an ignore-by-default signal → the pending bit is
  dropped (no such signals are defined yet).
- A custom user handler → the lowest-numbered pending handled signal
  is delivered (see below).

## Handler delivery

When a process has a pending, unblocked signal with a custom handler,
`sig_deliver()` rewrites the `irq_frame` that will resume it:

- The interrupted frame is copied into `sig_saved_frame`.
- On the user stack it places a two-word call frame
  `[esp]` = restorer address, `[esp+4]` = signal number, and points
  `eip`/`useresp` at the handler, so the handler sees an ordinary
  cdecl `handler(sig)` call.
- The restorer is a fixed user page at `0x00900000`
  (`USER_SIG_TRAMPOLINE`, mapped lazily on first delivery) containing
  `mov eax, SIG_RETURN; int 0x80`. When the handler returns, the
  stub restores the saved frame — registers, `eip`, and `useresp`
  included — so execution resumes exactly where it was interrupted.
- The delivered signal is added to `sig_blocked` for the duration of
  the handler and unblocked by `SIG_RETURN`.

Delivery happens from `ring3_signal_scan()` on IRQ0 (for both the
running process's live frame and READY processes' saved frames) and
from the `IO_READ`/`IO_GETCHAR` wait loops via
`ring3_signal_deliver_current()`. A signal that becomes pending while
a handler is already running (`sig_active != 0`) is deferred to a
later tick; fatal signals still kill immediately. Delivering into a
syscall frame abandons that syscall — there is no restart or
`EINTR` return.

## Sources of signals

- **Ctrl+C**: the keyboard driver tracks the Ctrl modifier and emits a
  `KEYBOARD_KEY_SIGINT` (0x05) control byte instead of `'c'`. When a
  Ring 3 foreground process exists, the keyboard ISR itself calls
  `ring3_signal_send()` for it — the signal lands even though the
  halted shell never reads the buffered byte. The byte stays buffered;
  whichever reader consumes it next (shell input loop or an
  `IO_READ`/`IO_GETCHAR` wait) may deliver `SIGINT` again, which is
  harmless because the signal is already pending or being handled.
  With no foreground process the byte is consumed by the shell, which
  echoes `^C` and discards the line being edited.
- **Ctrl+Z**: with Ctrl held, `z`/`Z` sends `SIGTSTP` directly to the
  vt foreground process from the keyboard ISR and is consumed without
  entering the line buffer (a buffered `^Z` byte would let the next
  reader self-deliver the signal). The default disposition releases
  the foreground slot, which returns it to the parent shell; the
  process continues running with its output suppressed until `fg`
  restores it.
- **`SIG_KILL` (`SYS_SIG`/1)**: `ecx` = pid, `edx` = signal number; marks the
  signal pending on the target process. Only `SIGINT`/`SIGKILL`/
  `SIGTSTP` are accepted; reserved numbers return -1. Returns 0 or -1.
- **`SIG_SIGNAL` (`SYS_SIG`/2)**: `ecx` = signal number, `edx` = handler
  (0 = default, 1 = ignore, otherwise a user address below
  `USER_SPACE_END`). Sets the disposition for the *current* process.
  `SIGKILL` cannot be caught; reserved numbers return -1.
  Returns 0 or -1.
- **`SIG_RETURN` (`SYS_SIG`/3)**: no arguments; restores the context saved
  at handler delivery. Invoked only by the kernel-placed restorer
  stub — user code should never call it directly. Returns the
  restored `eax`, or -1 when no handler is active.

## Current limitations

- Only one handler level is tracked: while `sig_active` is set,
  further handled signals stay pending instead of nesting (fatal
  signals still terminate immediately).
- An interrupted syscall is abandoned rather than restarted or
  reported (`EINTR`-style semantics are not implemented).
- The handler's return value is discarded; `sigreturn` restores the
  interrupted context's `eax`.
- No `sigprocmask`/`sigpending`/`sigsuspend` syscalls; `sig_blocked`
  is managed internally during handler execution only.
- No `wait`/exit-status reporting or IPC.
- Synchronous signals (e.g. a fault signal on page fault) are not
  generated; faults still terminate the process directly.
- `SIGSTOP` and full job control (process groups, terminal-generated
  stop for non-foreground reads) are not implemented; `SIGTSTP`
  backgrounds without suspending execution.
