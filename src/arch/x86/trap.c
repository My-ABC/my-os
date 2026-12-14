#include "trap.h"
#include "panic.h"
#include "serial.h"
#include "paging.h"
#include "ring3.h"
#include "syscall.h"

void isr3_handler(struct registers* regs) {
    panic_blue_screen("Breakpoint exception (INT3)", regs);
}

static int isr14_from_user(struct registers *regs) {
    return (regs->cs & 3U) == 3U || (regs->err_code & 0x4U) != 0U;
}

static uint32_t isr14_kill_current(struct registers *regs, const char *why) {
    struct irq_frame *kernel = ring3_terminate_current();
    if (kernel != 0) {
        serial_print("[PAGE FAULT] ");
        serial_print(why);
        serial_print("\n");
        return (uint32_t)kernel;
    }
    panic_blue_screen(why, regs);
    return 0;
}

uint32_t isr14_handler(struct registers* regs) {
    uint32_t fault_addr = 0;
    __asm__ volatile ("mov %%cr2, %0" : "=r" (fault_addr));
    int from_user = isr14_from_user(regs);

    serial_print("[PAGE FAULT] CR2=");
    serial_print_hex(fault_addr);
    serial_print(" error=");
    serial_print_hex(regs->err_code);
    serial_print("\n");

    if ((regs->err_code & 0x1U) == 0U) {
        /* Heap addresses must belong to a live allocation node before
         * demand-mapping is allowed; image/stack ranges keep the
         * registered-window check. Wild or freed heap VAs are killed. */
        int permitted = paging_is_user_address(fault_addr) &&
            (ring3_user_range_permitted(fault_addr) ||
             sys_user_heap_allocated(fault_addr));
        if (permitted && ring3_demand_map_page(fault_addr)) {
            serial_print("[PAGE FAULT] Demand-mapped user page\n");
            return 0;
        }
        if (from_user) {
            return isr14_kill_current(regs,
                permitted ? "Out of memory for user page" : "Illegal user page fault");
        }
        panic_blue_screen(permitted ? "Out of physical memory" : "Illegal kernel page fault",
                          regs);
        return 0;
    }

    if (from_user) {
        return isr14_kill_current(regs, "User protection violation");
    }
    panic_blue_screen("Kernel protection fault", regs);
    return 0;
}
