#ifndef _SIGNAL_H
#define _SIGNAL_H

#include "stdint.h"
#include "regs.h"

/* Implemented signal numbers; other values are reserved */
#define SIGINT    2
#define SIGKILL   9
#define SIGCONT   18  /* sent when a process is granted the vt foreground;
                        default action ignores it (like POSIX continue) */
#define SIGTSTP   20   /* Ctrl+Z: default action returns the vt foreground
                        slot to the parent (background); catchable */
#define SIG_VALID(sig) ((sig) == SIGINT || (sig) == SIGKILL || \
                        (sig) == SIGCONT || (sig) == SIGTSTP)

#define NSIG      32

#define SIG_DFL   0U   /* default action: terminate (or ignore for a few) */
#define SIG_IGN   1U   /* ignore */

/* Signals that cannot be caught, blocked, or ignored */
#define SIG_UNCATCHABLE(sig) ((sig) == SIGKILL)

/* Signals whose default action is to be ignored */
#define SIG_DEFAULT_IGNORE(sig) ((sig) == SIGCONT)

/* ring3.c signal API (implemented there because it owns process state) */
int  ring3_signal_send(uint32_t pid, uint32_t sig);
int  ring3_signal_set_handler(uint32_t sig, uint32_t handler);
uint32_t ring3_signal_pending_fatal(void);
int  ring3_signal_deliver_current(struct irq_frame *frame);
uint32_t ring3_signal_sigreturn(struct irq_frame *frame);
void ring3_signal_scan(struct irq_frame *frame);

#endif
