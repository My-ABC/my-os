from common import IntegrationFailure


def check_signal_handler_delivery(session):
    """Ctrl+C must invoke the user-registered SIGINT handler and resume
    the interrupted context via SIG_RETURN."""
    sig_start = len(session.serial_data)
    session.send_line("run sigdemo.elf")
    session.wait_for_regex(rb"\[ELF\] Loaded ELF32 entry=", start=sig_start,
                           timeout=8)
    session.wait_for_regex(rb"SIGDEMO-ARMED", start=sig_start, timeout=8)

    # Ctrl+C -> shell sends SIGINT to the foreground process; the next
    # timer tick (or syscall wait) delivers it to sig_handler.
    session.monitor.sendall(b"sendkey ctrl-c\n")
    session.monitor_read_until(b"(qemu)", 3)
    session.wait_for_regex(rb"\[SIG\] Deliver sig 2", start=sig_start,
                           timeout=8)
    session.wait_for_regex(rb"SIGDEMO-HANDLED", start=sig_start, timeout=8)
    session.wait_for_regex(rb"\[SIG\] sigreturn", start=sig_start, timeout=8)
    session.wait_for_regex(rb"SIGDEMO-AFTER", start=sig_start, timeout=8)
    session.wait_for_regex(rb"SIGDEMO-DONE", start=sig_start, timeout=8)
    if b"SIGDEMO-FAIL" in session.serial_data[sig_start:]:
        raise IntegrationFailure("sigdemo.elf reported SIGDEMO-FAIL")

    ps_start = len(session.serial_data)
    session.send_line("ps")
    session.wait_for_regex(rb"\[PS\] 10 DEAD", start=ps_start, timeout=8)
    session.pass_check("SIGINT handler delivery and sigreturn context restore")


def check_signal_forged_useresp(session):
    """A process that forges its user esp far outside the private stack
    window must be killed on signal delivery — the kernel must never
    write the signal frame through the forged pointer."""
    sig_start = len(session.serial_data)
    session.send_line("run forgesp.elf")
    session.wait_for_regex(rb"FORGESP-ARMED", start=sig_start, timeout=8)

    session.monitor.sendall(b"sendkey ctrl-c\n")
    session.monitor_read_until(b"(qemu)", 3)
    session.wait_for_regex(rb"\[SIG\] killed pid \d+: forged user stack pointer",
                           start=sig_start, timeout=8)
    session.read_serial(0.5)
    if b"FORGESP-HANDLED" in session.serial_data[sig_start:]:
        raise IntegrationFailure(
            "forgesp.elf handler ran despite forged useresp")

    # Kernel must still be alive and the shell responsive afterwards.
    session.send_line("echo forged-ok")
    session.wait_for("forged-ok", timeout=8)
    session.pass_check("forged useresp signal delivery rejected, process killed")


def check_elf_trampoline_reject(session):
    """An ELF PT_LOAD overlapping the sigreturn trampoline page must be
    refused with a dedicated error, not a misleading schedule failure."""
    sig_start = len(session.serial_data)
    session.send_line("run tramp.elf")
    session.wait_for_regex(
        rb"\[ELF\] Refusing to load segment overlapping sigreturn trampoline",
        start=sig_start, timeout=8)
    session.pass_check("ELF segment overlapping sigreturn trampoline rejected")
