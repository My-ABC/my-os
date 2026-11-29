#include "fs_lock.h"
#include "stdint.h"

static int fs_lock_depth;
static uint32_t fs_lock_flags;

void fs_lock_enter(void) {
    if (fs_lock_depth == 0) {
        __asm__ volatile("pushfl; popl %0; cli"
                         : "=r"(fs_lock_flags) : : "memory");
    }
    ++fs_lock_depth;
}

void fs_lock_leave(void) {
    if (fs_lock_depth > 0) {
        --fs_lock_depth;
    }
    if (fs_lock_depth == 0 && (fs_lock_flags & 0x200U) != 0U) {
        __asm__ volatile("sti" : : : "memory");
    }
}
