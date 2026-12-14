#ifndef _RING3_H
#define _RING3_H

#include "stdint.h"
#include "regs.h"
#include "paging.h"

extern void user_entry(void);

void ring0_to_ring3(uint32_t *ustack_top, void (*func)(void));
int ring3_schedule(void (*func)(void));
/* Takes ownership of `mm` on entry: on success the process slot owns it,
 * on any failure it is released. Callers must not free it afterwards. */
int ring3_schedule_mm(void (*func)(void), struct user_mm *mm,
                      uint32_t image_start, uint32_t image_end,
                      int foreground, int vt);
struct user_mm *ring3_current_mm(void);
struct irq_frame *ring3_timer_switch(struct irq_frame *frame);
struct irq_frame *ring3_yield_current(struct irq_frame *frame);
/* Sleep-aware yield: same diversion as ring3_yield_current but keeps
 * the process in RING3_PROCESS_SLEEPING so the scheduler skips it
 * until ring3_timer_switch wakes it at sleep_deadline. */
struct irq_frame *ring3_sleep_yield_current(struct irq_frame *frame);

/* Per-process sleep state used by SYS_TIME/TIME_SLEEP. sleep_deadline
 * is in PIT ticks (pit_ticks()); 0 means "not sleeping". */
uint32_t ring3_sleep_deadline(void);
void ring3_sleep_begin(uint32_t deadline_ticks);
void ring3_sleep_end(void);
uint32_t ring3_current_pid(void);
/* Mid-line IO_READ park/resume, per process slot. Kernel context is a
 * no-op. take() consumes the record and returns the parked byte count
 * for `buf` (-1 when absent/mismatched); park() records it before a
 * yield; clear() drops it. */
int32_t ring3_gets_take(char *buf);
void ring3_gets_park(char *buf, uint32_t pos);
void ring3_gets_clear(void);
uint32_t ring3_current_vt(void);
/* Per-process IO_READ line echo flag (IO_ECHO_SET). Default on;
 * 0 suppresses sys_gets' putchar echo for vim-like raw input. */
uint32_t ring3_get_echo(void);
void ring3_set_echo(uint32_t on);
/* Per-process screen-preserve flag (IO_SCREEN_PRESERVE). Default on:
 * the exiting foreground process keeps its final frame. 0 restores
 * the vt snapshot taken when it took the foreground. */
uint32_t ring3_get_screen_preserve(void);
void ring3_set_screen_preserve(uint32_t on);
int ring3_pid_vt(uint32_t pid);
uint32_t ring3_foreground_pid_vt(int vt);
uint32_t ring3_process_list(uint32_t *pids, uint32_t *states, uint32_t capacity);
int ring3_set_foreground(uint32_t pid);
int ring3_set_background(uint32_t pid);
int ring3_kill(uint32_t pid);
/* Mark every live non-current process on `vt` DEAD and release its
 * resources — used by the vt layer before respawning a dead shell so
 * orphaned children cannot keep the terminal busy. */
void ring3_kill_vt(uint32_t vt);
int ring3_user_range_permitted(uint32_t addr);
/* Demand-map one not-present page of the current process mm
 * (NX|USER|WRITABLE, zeroed). Shared by the isr14 fault path and
 * syscall buffer validation. */
int ring3_demand_map_page(uint32_t page);
struct irq_frame *ring3_terminate_current(void);

/* Fixed user page holding the signal restorer stub
 * (mov eax,(SYS_SIG<<8)|SIG_RETURN; int 0x80). Each process gets its
 * own private trampoline page inside its own address space. ELF
 * loaders must refuse PT_LOAD segments overlapping this page. */
#define USER_SIG_TRAMPOLINE     0x00900000U

#define RING3_PROCESS_UNUSED 0U
#define RING3_PROCESS_READY  1U
#define RING3_PROCESS_RUNNING 2U
#define RING3_PROCESS_DEAD   3U
#define RING3_PROCESS_SLEEPING 4U
#define RING3_PROCESS_COUNT  4U

#endif