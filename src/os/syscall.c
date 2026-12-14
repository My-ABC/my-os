#include "syscall.h"
#include "rtc.h"
#include "stdio.h"
#include "vga.h"
#include "acpi.h"
#include "serial.h"
#include "paging.h"
#include "pmm.h"
#include "string.h"
#include "ring3.h"
#include "signal.h"
#include "keyboard.h"
#include "fat32.h"
#include "heap.h"
#include "tsc.h"
#include "pit.h"
#include "elf.h"
#include "fs_lock.h"
#include "vt.h"

#define SYSFS_MAX_FDS USER_FS_MAX_FDS
#define SYSFS_PATH_MAX USER_FS_PATH_MAX

extern const uint8_t elf_demo_start[];
extern const uint8_t elf_demo_end[];

/* Set by PROC_EXIT; the syscall stub switches to this kernel frame instead
 * of returning to the exiting process. */
uint32_t syscall_exit_frame;

/* Returns 1 after marking the current process for termination via the
 * saved kernel frame (same mechanism as PROC_EXIT). */
static int sys_signal_fatal_abort(void) {
    if (!ring3_signal_pending_fatal()) return 0;
    struct irq_frame *frame = ring3_terminate_current();
    if (frame != 0) syscall_exit_frame = (uint32_t)frame;
    return 1;
}

/* Returns 1 when the wait loop must stop: either a fatal signal killed
 * the process, or a handled signal redirected `frame` into its handler
 * (the in-flight syscall is abandoned, like an interrupted call). */
static int sys_signal_check(struct irq_frame *frame) {
    if (sys_signal_fatal_abort()) return 1;
    if (ring3_signal_deliver_current(frame)) return 1;
    return 0;
}

extern uint32_t syscall_switch_frame;

/* Yield the CPU while waiting for keyboard input. The saved user frame's
 * EIP is rewound past `int 0x80` (CD 80) so the syscall restarts from
 * scratch when the process is rescheduled. Yields to the kernel idle
 * context on every wait iteration so deferred kernel work (vt_service)
 * is not starved by a lone blocked process. Returns nonzero when
 * yielded. */
static int sys_keyboard_wait_yield(struct irq_frame *frame) {
    if (ring3_current_pid() == 0U) return 0;
    /* Always yield to the kernel idle context while waiting for a
     * key, even when no other Ring 3 process is runnable. The idle
     * loop (shell supervisor / kernel shell) owns vt_service() and
     * other deferred work; without this a lone process blocked in
     * IO_GETCHAR would starve it forever. */
    struct irq_frame *kframe = ring3_yield_current(frame);
    if (kframe == 0) return 0;
    /* Rewind EIP past `int 0x80` (CD 80) only after the yield
     * succeeded: the resumed frame re-executes the syscall with the
     * register state saved in the frame. The syscall stub writes the
     * handler's return value into the frame's eax slot before the
     * diversion, so callers must return the packed (class<<8)|op
     * restart word on this path — that is what makes the restarted
     * int 0x80 dispatch the same syscall again. */
    frame->eip -= 2;
    syscall_switch_frame = (uint32_t)kframe;
    return 1;
}

/* Mid-line yield resume state lives on the process slot itself
 * (ring3_gets_*): a yield restarts the whole syscall, so characters
 * already consumed would be lost. Per-process storage has no pid-slot
 * collisions, and kill/terminate clears it via release_process_resources
 * so a reused slot never inherits a dangling buf pointer. */

/* gets() variant that stops when a signal is delivered, fatal, or the
 * CPU is yielded to another process. Returns 0 on a completed line,
 * 1 on a signal abort, 2 when the wait was yielded (the syscall is
 * restarted on resume, so callers must return the packed
 * (class<<8)|op restart word to the stub). */
static int sys_gets(char *buf, int size, struct irq_frame *frame) {
    int i = 0;
    int vt = (int)ring3_current_vt();
    int echo = (int)ring3_get_echo();
    int32_t parked = ring3_gets_take(buf);
    if (parked > 0) i = parked;
    while (i < size - 1) {
        /* Only the foreground process on this vt may consume keys;
         * a background reader (e.g. the shell while `run` hosts a
         * child) waits without stealing keystrokes. */
        char c = ring3_foreground_pid_vt(vt) == ring3_current_pid()
                     ? keyboard_getchar_vt(vt) : 0;
        if (c == KEYBOARD_KEY_SIGINT) {
            ring3_signal_send(ring3_current_pid(), SIGINT);
            if (sys_signal_check(frame)) {
                /* A fatal abort already switched to the kernel CR3 and
                 * released the mm; writing buf there would fault. */
                if (syscall_exit_frame == 0U) buf[i] = '\0';
                ring3_gets_clear();
                return 1;
            }
            continue;
        }
        if (c == 0) {
            if (sys_signal_check(frame)) {
                if (syscall_exit_frame == 0U) buf[i] = '\0';
                ring3_gets_clear();
                return 1;
            }
            /* Yield whenever no key is pending — including mid-line:
             * the consumed prefix is parked on the process slot so the
             * restarted syscall resumes the same line. Without this a
             * process that typed part of a line and walked away hlt'd
             * in kernel context and starved the idle loop (vt_service)
             * and every other process until Enter. */
            ring3_gets_park(buf, (uint32_t)i);
            if (sys_keyboard_wait_yield(frame)) return 2;
            ring3_gets_clear();
            __asm__ volatile ("hlt" ::: "memory");
            continue;
        }
        if (c == '\n' || c == '\r') {
            buf[i] = '\0';
            if (echo) putchar('\n');
            ring3_gets_clear();
            return 0;
        } else if (c == '\b') {
            if (i > 0) {
                i--;
                if (echo) {
                    putchar('\b');
                    putchar(' ');
                    putchar('\b');
                }
            }
        } else {
            buf[i++] = c;
            if (echo) putchar(c);
        }
    }
    buf[i] = '\0';
    ring3_gets_clear();
    return 0;
}
uint32_t syscall_switch_frame;

/* The fd table and cwd are per-process state living in user_mm
 * (R11-P1-2): sysfs_fds[] used to be a single global array, so any
 * ring3 process could read or close another process's descriptors and
 * relative paths resolved against a shared cwd. */

static uint32_t user_pages_for_size(uint32_t size) {
    return (size + PAGE_SIZE - 1U) / PAGE_SIZE;
}

static void user_unmap_all(struct user_mm *mm,
                            struct user_heap_node *node);

/* Restore every page of a heap block: free unmaps the whole VA range
 * (first page included), so reuse must remap all of it. */
static uint32_t user_restore_pages(struct user_mm *mm,
                                   struct user_heap_node *node) {
    for (uint32_t page = 0; page < node->pages; ++page) {
        uint32_t virtual_addr = node->start_addr + page * PAGE_SIZE;
        if (paging_mm_get_phys(mm, virtual_addr) == 0U) {
            uint64_t physical = pmm_alloc_page();
            if (physical == 0U) {
                user_unmap_all(mm, node);
                return 0;
            }
            if (!paging_mm_map(mm, virtual_addr, physical,
                               PAGE_PRESENT | PAGE_WRITABLE | PAGE_USER |
                               PAGE_NX)) {
                pmm_free_page(physical);
                user_unmap_all(mm, node);
                return 0;
            }
        }
    }
    return 1;
}

/* Unmap every page of a heap block and return the frames to the PMM.
 * Page 0 is included: a freed block must leave no mapped page behind,
 * otherwise a stale pointer could keep writing to it silently (UAF). */
static void user_unmap_all(struct user_mm *mm,
                           struct user_heap_node *node) {
    for (uint32_t page = 0; page < node->pages; ++page) {
        uint32_t virtual_addr = node->start_addr + page * PAGE_SIZE;
        uint64_t physical_addr = paging_mm_get_phys(mm, virtual_addr);
        paging_mm_unmap(mm, virtual_addr);
        if (physical_addr != 0U) {
            pmm_free_page(physical_addr & ~(uint64_t)(PAGE_SIZE - 1U));
        }
    }
}

/* Roll back pages mapped by an allocation attempt. The caller passes only
 * the prefix whose paging_mm_map calls succeeded. */
static void user_release_mapped_pages(struct user_mm *mm,
                                      uint32_t start_addr,
                                      uint32_t pages) {
    for (uint32_t page = 0; page < pages; ++page) {
        uint32_t virtual_addr = start_addr + page * PAGE_SIZE;
        uint64_t physical_addr = paging_mm_get_phys(mm, virtual_addr);
        if (physical_addr == 0U) {
            continue;
        }
        paging_mm_unmap(mm, virtual_addr);
        pmm_free_page(physical_addr & ~(uint64_t)(PAGE_SIZE - 1U));
    }
}

static struct user_heap_node *user_find_node(struct user_mm *mm,
                                             uint32_t start_addr) {
    struct user_heap_node *node = mm->heap_list;
    while (node != 0) {
        if (node->start_addr == start_addr) {
            return node;
        }
        node = node->next;
    }
    return 0;
}

static void *user_alloc(struct user_mm *mm, uint32_t size) {
    if (mm == 0) {
        return 0;
    }
    /* Reject up front anything that can never fit: the heap spans less
     * than 1 GiB, and pages * PAGE_SIZE is computed in 32 bits — a
     * huge size must not wrap the bounds check below. */
    if (size == 0U || size > USER_HEAP_END - USER_HEAP_START) {
        return 0;
    }

    uint32_t pages = user_pages_for_size(size);

    /* First-fit reuse of cached free nodes; all list links and allocation
     * metadata stay in kernel memory and cannot be forged by the user. */
    struct user_heap_node **free_link = &mm->free_list;
    while (*free_link != 0) {
        struct user_heap_node *node = *free_link;
        if (node->pages < pages) {
            free_link = &node->free_next;
            continue;
        }
        if (!user_restore_pages(mm, node)) {
            return 0;
        }
        *free_link = node->free_next;
        node->free_next = 0;
        node->free = 0;
        node->size = size;
        return (void *)(uint32_t)node->start_addr;
    }

    uint32_t address = (mm->user_heap_next + PAGE_SIZE - 1U) & ~(PAGE_SIZE - 1U);
    if (address < USER_HEAP_START || address + pages * PAGE_SIZE < address ||
        address + pages * PAGE_SIZE > USER_HEAP_END) {
        return 0;
    }

    /* Allocate the kernel-side node first so a kmalloc failure does
     * not leave freshly mapped pages behind. */
    struct user_heap_node *node =
        (struct user_heap_node *)kmalloc(sizeof(*node));
    if (node == 0) {
        return 0;
    }

    for (uint32_t page = 0; page < pages; ++page) {
        uint64_t physical = pmm_alloc_page();
        if (physical == 0U) {
            user_release_mapped_pages(mm, address, page);
            kfree(node);
            return 0;
        }
        if (!paging_mm_map(mm, address + page * PAGE_SIZE, physical,
                           PAGE_PRESENT | PAGE_WRITABLE | PAGE_USER |
                           PAGE_NX)) {
            pmm_free_page(physical);
            user_release_mapped_pages(mm, address, page);
            kfree(node);
            return 0;
        }
    }

    node->start_addr = address;
    node->pages = pages;
    node->size = size;
    node->free = 0;
    node->next = mm->heap_list;
    node->free_next = 0;
    mm->heap_list = node;
    mm->user_heap_next = address + pages * PAGE_SIZE;
    return (void *)(uint32_t)address;
}

static void user_free(struct user_mm *mm, void *ptr) {
    if (ptr == 0 || mm == 0) {
        return;
    }
    /* ptr IS the data pointer: it must equal a live node's
     * start_addr. Anything else — interior pointers, foreign
     * addresses, already-freed blocks — is ignored. */
    struct user_heap_node *node =
        user_find_node(mm, (uint32_t)ptr);
    if (node == 0 || node->free != 0U) {
        return;
    }

    user_unmap_all(mm, node);
    node->free = 1;
    node->size = 0;
    node->free_next = mm->free_list;
    mm->free_list = node;
}

static void *user_realloc(struct user_mm *mm, void *ptr, uint32_t size) {
    if (mm == 0) {
        return 0;
    }
    if (ptr == 0) {
        return user_alloc(mm, size);
    }
    if (size == 0U) {
        user_free(mm, ptr);
        return 0;
    }
    /* Same overflow guard as user_alloc: user_pages_for_size(size)
     * must not wrap the comparison below. */
    if (size > USER_HEAP_END - USER_HEAP_START) {
        return 0;
    }

    struct user_heap_node *node =
        user_find_node(mm, (uint32_t)ptr);
    if (node == 0 || node->free != 0U) {
        return 0;
    }

    if (user_pages_for_size(size) <= node->pages) {
        node->size = size;
        return ptr;
    }

    void *new_ptr = user_alloc(mm, size);
    if (new_ptr == 0) {
        return 0;
    }
    /* node->size is kernel-trusted metadata: it was a validated
     * request size and never exceeds the block's mapped capacity
     * (pages * PAGE_SIZE), so the copy stays inside live user pages. */
    uint32_t copy_size = node->size < size ? node->size : size;
    memcpy(new_ptr, ptr, copy_size);
    user_free(mm, ptr);
    return new_ptr;
}

uint32_t sys_user_heap_contains(uint32_t addr) {
    return addr >= USER_HEAP_START && addr < USER_HEAP_END;
}

/* 1 when `addr` falls inside a live (allocated, not freed) heap
 * node's VA range in the current process's mm. Demand-mapping is only
 * legitimate for pages an allocation actually owns — a wild pointer
 * or a released block must fault instead of being silently mapped
 * (R11-P1-3). */
static int user_heap_node_contains(struct user_mm *mm, uint32_t addr) {
    struct user_heap_node *node = mm->heap_list;
    while (node != 0) {
        if (node->free == 0U) {
            uint32_t start = node->start_addr;
            uint32_t end = start + node->pages * PAGE_SIZE;
            if (addr >= start && addr < end) {
                return 1;
            }
        }
        node = node->next;
    }
    return 0;
}

uint32_t sys_user_heap_allocated(uint32_t addr) {
    if (!sys_user_heap_contains(addr)) return 0;
    struct user_mm *mm = ring3_current_mm();
    if (mm == 0) return 0;
    return (uint32_t)user_heap_node_contains(mm, addr);
}

/* Validate that every page covering [addr, addr+len) is mapped for
 * the requested access in the current process's address space.
 * Range-permission checks are not sufficient: a permitted-but-unmapped
 * page (e.g. an unregistered image range or a not-yet-demand-paged
 * stack page) would fault in kernel context and panic. The PTE must
 * be present and user-accessible; write targets additionally require
 * PAE_WRITABLE. This also rejects the borrowed supervisor identity
 * map below 4 MiB that paging_mm_create copies into every user_mm —
 * without the USER/WRITABLE checks a syscall pointer into that range
 * would read/write arbitrary physical memory as the kernel.
 * Callers go through sys_user_page_ensure, which demand-maps
 * permitted-but-unmapped pages before falling back to this check. */
static int sys_user_page_ok(uint32_t page, int writable) {
    struct user_mm *mm = ring3_current_mm();
    if (mm == 0) return 0;
    uint64_t pte = paging_mm_get_pte(mm, page);
    if ((pte & PAE_PRESENT) == 0U || (pte & PAE_USER) == 0U) return 0;
    if (writable != 0 && (pte & PAE_WRITABLE) == 0U) return 0;
    return 1;
}

/* Like sys_user_page_ok, but first demand-maps a permitted-but-
 * unmapped page (stack growth window or a live heap node's range) via
 * ring3_demand_map_page — the same helper the isr14 fault path uses.
 * Syscall buffers therefore get identical on-demand semantics to
 * plain user accesses: a stack array need not be pre-faulted before
 * IO_READ/FS/RTC-style calls. Pages outside the permitted ranges, protected
 * PTEs, and allocation failures still fail the check. */
static int sys_user_page_ensure(uint32_t page, int writable) {
    if (sys_user_page_ok(page, writable)) return 1;
    if (!paging_is_user_address(page)) return 0;
    if (!ring3_user_range_permitted(page) &&
        sys_user_heap_allocated(page) == 0U) {
        return 0;
    }
    if (!ring3_demand_map_page(page)) return 0;
    return sys_user_page_ok(page, writable);
}

static int sys_user_buffer_ok(uint32_t addr, uint32_t len, int writable) {
    if (len == 0U) return 1;
    if (addr >= USER_SPACE_END || len > USER_SPACE_END - addr) return 0;
    uint32_t last = addr + len - 1U;
    for (uint32_t page = addr & ~(PAGE_SIZE - 1U); page <= last;
         page += PAGE_SIZE) {
        if (!sys_user_page_ensure(page, writable)) {
            return 0;
        }
    }
    return 1;
}

/* Copy a NUL-terminated user string into a kernel buffer, bounded by
 * dst_size. Returns the string length (excluding NUL) or -1. */
static int sys_copy_user_string(uint32_t addr, char *dst, uint32_t dst_size) {
    if (addr >= USER_SPACE_END || dst_size < 2U) return -1;
    uint32_t checked_page = 0xFFFFFFFFU;
    for (uint32_t i = 0; i + 1U < dst_size; ++i) {
        uint32_t a = addr + i;
        if (a >= USER_SPACE_END) return -1;
        uint32_t page = a & ~(PAGE_SIZE - 1U);
        if (page != checked_page) {
            if (!sys_user_page_ensure(page, 0)) return -1;
            checked_page = page;
        }
        char c = *(const volatile char *)a;
        dst[i] = c;
        if (c == '\0') return (int)i;
    }
    return -1;
}

struct readdir_ctx {
    char *buf;
    uint32_t len;
    uint32_t cap;
};

static struct readdir_ctx sysfs_readdir_ctx;

/* fat32_list_directory callback: append "d name\n" or "- name\n" lines.
 * Runs with no file I/O, only writes into the kernel staging buffer. */
static void sysfs_readdir_cb(const char *name, uint32_t attr,
                             uint32_t size) {
    struct readdir_ctx *ctx = &sysfs_readdir_ctx;
    uint32_t nlen = 0;
    while (name[nlen] != '\0' && nlen < 255U) ++nlen;
    uint32_t need = 2U + nlen + 1U;
    if (ctx->len + need > ctx->cap) return;
    char *p = ctx->buf + ctx->len;
    *p++ = (attr & 0x10U) ? 'd' : '-';
    *p++ = ' ';
    memcpy(p, name, nlen);
    p += nlen;
    *p++ = '\n';
    ctx->len += need;
    (void)size;
}

static int sysfs_resolve_path(struct user_mm *mm, uint32_t user_path,
                              char *out, uint32_t out_size) {
    if (!fat32_mounted() || mm == 0) return -1;
    char input[SYSFS_PATH_MAX];
    if (sys_copy_user_string(user_path, input, sizeof(input)) < 0) return -1;
    return fat32_resolve_path_in(input, out, out_size, mm->fs_cwd);
}

/* Resolve an already-copied path string against the process cwd.
 * fs_lock callers must copy the user path BEFORE entering the
 * critical section: nothing under fs_lock may dereference a user
 * pointer (an exception there can kill the process mid-operation and
 * leak the cli state / a stale lock depth). */
static int sysfs_resolve_copied(struct user_mm *mm, const char *input,
                                char *out, uint32_t out_size) {
    if (!fat32_mounted() || mm == 0) return -1;
    return fat32_resolve_path_in(input, out, out_size, mm->fs_cwd);
}

static int sysfs_fd_index(struct user_fs_fd *fds, uint32_t fd) {
    return fd < SYSFS_MAX_FDS && fds[fd].used != 0U ? (int)fd : -1;
}

/* `path` must already be resolved to an absolute normalized path —
 * resolution (including the user-string copy) happens before
 * fs_lock_enter in sys_fs_dispatch. */
static int sysfs_fopen(struct user_mm *mm, const char *path,
                       uint32_t mode) {
    if (mm == 0 || path == 0 || mode > SYSFS_O_RDWR) return -1;

    uint32_t size = 0U;
    int is_dir = 0;
    int exists = fat32_stat(path, &size, &is_dir) == 0;
    if (is_dir != 0 || (exists == 0 && mode == SYSFS_O_RDONLY)) return -1;

    for (uint32_t i = 0; i < SYSFS_MAX_FDS; ++i) {
        if (mm->fs_fds[i].used == 0U) {
            mm->fs_fds[i].used = 1U;
            mm->fs_fds[i].mode = (uint8_t)mode;
            mm->fs_fds[i].offset = 0U;
            strncpy(mm->fs_fds[i].path, path, SYSFS_PATH_MAX - 1U);
            mm->fs_fds[i].path[SYSFS_PATH_MAX - 1U] = '\0';
            return (int)i;
        }
    }
    return -1;
}

/* Release every fd owned by `mm`. Entries carry no kernel handle —
 * FS_CLOSE only clears the slot — so dropping the table is the whole
 * close operation. Called from release_process_resources so kill and
 * exit paths cannot leak descriptors into a reused mm slot. */
void sysfs_close_all(struct user_mm *mm) {
    if (mm != 0) {
        memset(mm->fs_fds, 0, sizeof(mm->fs_fds));
    }
}

/* Locked half of FS_READ: slurp the file into a kernel buffer and
 * compute the chunk. Returns 1 with a kmalloc'd buffer in *kbuf_out
 * (caller frees after copying to user), 0 on EOF/empty, -1 on error. */
static int sysfs_fread_locked(struct user_fs_fd *fd, uint32_t size,
                              uint8_t **kbuf_out, uint32_t *chunk_out,
                              uint32_t *off_out) {
    *kbuf_out = 0;
    *chunk_out = 0;
    *off_out = 0;
    if (size == 0U) return 0;

    uint8_t *kbuf = (uint8_t *)kmalloc(FAT32_MAX_FILE_SIZE);
    if (kbuf == 0) return -1;
    uint32_t file_size = 0U;
    if (fat32_read_file(fd->path, kbuf, FAT32_MAX_FILE_SIZE,
                        &file_size) != 0) {
        kfree(kbuf);
        return -1;
    }
    if (fd->offset >= file_size) {
        kfree(kbuf);
        return 0;
    }
    uint32_t chunk = size;
    if (chunk > file_size - fd->offset) chunk = file_size - fd->offset;
    /* kbuf holds the whole file from byte 0; the caller must copy
     * from kbuf + *off_out, not kbuf. */
    *off_out = fd->offset;
    fd->offset += chunk;
    *kbuf_out = kbuf;
    *chunk_out = chunk;
    return 1;
}

/* Unlocked half of FS_WRITE: validate and copy the user buffer into
 * a kernel staging buffer. Returns the kmalloc'd buffer, or 0. */
static uint8_t *sysfs_fwrite_stage(struct user_fs_fd *fd, uint32_t buf,
                                   uint32_t size) {
    if (fd->mode != SYSFS_O_RDWR) return 0;
    if (!sys_user_buffer_ok(buf, size, 0)) return 0;
    if (size == 0U) return (uint8_t *)1;
    if ((uint64_t)fd->offset + size > FAT32_MAX_FILE_SIZE) return 0;

    uint8_t *ubuf = (uint8_t *)kmalloc(size);
    if (ubuf == 0) return 0;
    memcpy(ubuf, (const void *)buf, size);
    return ubuf;
}

/* Locked half of FS_WRITE: merge the staged bytes into the file.
 * `ubuf` is kernel memory (or the (uint8_t*)1 empty marker). */
static int sysfs_fwrite_commit(struct user_fs_fd *fd, const uint8_t *ubuf,
                               uint32_t size) {
    if (size == 0U) return 0;

    uint32_t old_size = 0U;
    int is_dir = 0;
    int exists = fat32_stat(fd->path, &old_size, &is_dir) == 0;
    if (exists != 0 && is_dir != 0) return -1;

    uint32_t needed = fd->offset + size;
    if (needed < old_size) needed = old_size;
    uint8_t *kbuf = (uint8_t *)kmalloc(needed);
    if (kbuf == 0) return -1;
    memset(kbuf, 0, needed);
    if (exists != 0) {
        uint32_t got = 0U;
        if (fat32_read_file(fd->path, kbuf, needed, &got) != 0) {
            kfree(kbuf);
            return -1;
        }
    }
    memcpy(kbuf + fd->offset, ubuf, size);
    if (fat32_write_file(fd->path, kbuf, needed) != 0) {
        kfree(kbuf);
        return -1;
    }
    fd->offset += size;
    kfree(kbuf);
    return (int)size;
}

static uint32_t sys_fs_dispatch(uint32_t op, uint32_t a1, uint32_t a2,
                                uint32_t a3);

uint32_t syscall_handler(struct irq_frame *frame) {
    syscall_exit_frame = 0U;
    syscall_switch_frame = 0U;
    /* class/op are packed into eax: ah = class, al = op. ebx is no
     * longer part of the ABI. */
    uint32_t klass = (frame->eax >> 8) & 0xFFU;
    uint32_t op = frame->eax & 0xFFU;
    /* Value the yield-restart paths return: it lands in the frame's
     * eax slot, so the restarted int 0x80 re-decodes the same
     * class/op from ah/al. */
    uint32_t restart = (klass << 8) | op;
    uint32_t a1 = frame->ecx;
    uint32_t a2 = frame->edx;
    uint32_t a3 = frame->esi;

    switch (klass) {
        case SYS_IO:
            switch (op) {
                case IO_WRITE:
                case IO_WRITE_ERR: { // a1: const char *str
                    uint32_t pid = ring3_current_pid();
                    if (pid == 0U ||
                        pid != ring3_foreground_pid_vt((int)ring3_current_vt())) {
                        return 0;
                    }
                    /* Copy the user string into a bounded kernel buffer
                     * first: a bad pointer or a missing NUL used to fault
                     * in kernel context and panic. Cap at 4096 bytes. */
                    char *text = (char *)kmalloc(IO_WRITE_MAX + 1U);
                    if (text == 0) return (uint32_t)-1;
                    int len = sys_copy_user_string(a1, text,
                                                  IO_WRITE_MAX + 1U);
                    if (len < 0 || len > IO_WRITE_MAX) {
                        kfree(text);
                        return (uint32_t)-1;
                    }
                    vga_print(text);
                    /* stderr 与 stdout 共用屏幕字节流（颜色由 ANSI
                     * 转义控制）；仅串口日志区分来源。 */
                    if (op == IO_WRITE_ERR) serial3_print("[STDERR] ");
                    serial3_print(text);
                    kfree(text);
                    return 0;
                }
                case IO_READ: // a1: char *buf, a2: size
                    /* a2 arrives as uint32_t; sys_gets takes int, so
                     * values > INT32_MAX wrap negative. Reject non-
                     * positive sizes and buffers that are not wholly
                     * inside permitted user ranges before any write. */
                    if ((int32_t)a2 <= 0 ||
                        !sys_user_buffer_ok(a1, (uint32_t)(int32_t)a2, 1)) {
                        return (uint32_t)-1;
                    }
                    int gets_rc = sys_gets((char *)a1, (int)a2, frame);
                    if (gets_rc == 2) {
                        /* Yielded: the frame's eip was rewound and the
                         * stub diverts to the kernel context. Returning
                         * `restart` lands (SYS_IO<<8)|IO_READ in the
                         * saved eax slot so the restarted int 0x80
                         * re-dispatches IO_READ with the original
                         * arguments. */
                        return restart;
                    }
                    if (gets_rc != 0) {
                        return (uint32_t)-1;
                    }
                    /* POSIX-style: return the line length in bytes
                     * (excluding the NUL terminator); 0 = empty line. */
                    return (uint32_t)strlen((const char *)a1);
                case IO_GETCHAR: {
                    int vt = (int)ring3_current_vt();
                    for (;;) {
                        char c = ring3_foreground_pid_vt(vt) == ring3_current_pid()
                                     ? keyboard_getchar_vt(vt) : 0;
                        if (c == KEYBOARD_KEY_SIGINT) {
                            /* Ctrl+C read by the syscall itself: deliver SIGINT
                             * to ourselves, then honor the disposition. */
                            ring3_signal_send(ring3_current_pid(), SIGINT);
                            if (sys_signal_check(frame)) return 0;
                            continue;
                        }
                        if (c != 0) return (uint8_t)c;
                        if (sys_signal_check(frame)) return 0;
                        /* Same yield-restart contract as IO_READ: the
                         * stub writes this return into the frame's eax
                         * slot, so `restart` makes int 0x80 re-dispatch
                         * IO_GETCHAR on resume. */
                        if (sys_keyboard_wait_yield(frame)) return restart;
                        __asm__ volatile ("hlt" ::: "memory");
                    }
                }
                case IO_GETCHAR_NB: {
                    /* Non-blocking poll: 0 when no key is buffered or the
                     * caller is not the vt foreground process. The Ctrl+C
                     * marker is consumed silently — IRQ1 already sent
                     * SIGINT to the foreground pid. */
                    int vt = (int)ring3_current_vt();
                    if (ring3_foreground_pid_vt(vt) != ring3_current_pid() ||
                        !keyboard_hit_vt(vt)) {
                        return 0;
                    }
                    char c = keyboard_getchar_vt(vt);
                    if (c == KEYBOARD_KEY_SIGINT) return 0;
                    return (uint32_t)(uint8_t)c;
                }
                case IO_CLEAR:
                    /* Display ops follow foreground ownership like
                     * IO_WRITE: a backgrounded game keeps calling
                     * con_cursor_set/con_clear in its loop, and without
                     * this gate it would keep moving the shared vt
                     * cursor (or wiping the shell's restored screen). */
                    if (ring3_current_pid() == 0U ||
                        ring3_current_pid() !=
                            ring3_foreground_pid_vt(
                                (int)ring3_current_vt())) {
                        return 0;
                    }
                    vga_clear();
                    return 0;
                case IO_CURSOR_GET: {
                    uint16_t row = 0, col = 0;
                    vga_get_cursor(&row, &col);
                    return ((uint32_t)row << 16) | col;
                }
                case IO_CURSOR_SET:
                    if (ring3_current_pid() == 0U ||
                        ring3_current_pid() !=
                            ring3_foreground_pid_vt(
                                (int)ring3_current_vt())) {
                        return 0;
                    }
                    vga_set_cursor((uint16_t)a1, (uint16_t)a2);
                    return 0;
                case IO_CURSOR_HIDE:
                case IO_CURSOR_SHOW:
                    if (ring3_current_pid() == 0U ||
                        ring3_current_pid() !=
                            ring3_foreground_pid_vt(
                                (int)ring3_current_vt())) {
                        return 0;
                    }
                    vga_set_cursor_visible(op == IO_CURSOR_SHOW);
                    return 0;
                case IO_CONSOLE_INFO:
                    return ((uint32_t)vga_rows() << 16) | vga_columns();
                case IO_ECHO_SET:
                    /* Per-process IO_READ echo flag; sys_gets reads it
                     * on entry so mid-line yields keep the new value. */
                    ring3_set_echo(a1);
                    return 0;
                case IO_SCREEN_PRESERVE:
                    ring3_set_screen_preserve(a1);
                    return 0;
                case IO_SCREEN_SAVE:
                case IO_SCREEN_RESTORE:
                    /* Snapshot ops are display ownership too: a
                     * backgrounded process must not overwrite the
                     * visible screen or poison the shell's snapshot. */
                    if (ring3_current_pid() == 0U ||
                        ring3_current_pid() !=
                            ring3_foreground_pid_vt(
                                (int)ring3_current_vt())) {
                        return (uint32_t)-1;
                    }
                    return (op == IO_SCREEN_SAVE
                                ? vt_screen_save((int)ring3_current_vt())
                                : vt_screen_restore(
                                      (int)ring3_current_vt())) == 0
                               ? 0U : (uint32_t)-1;
                default:
                    return (uint32_t)-1;
            }
        case SYS_TIME:
            switch (op) {
                case TIME_GET: {
                    rtc_time_t time;
                    rtc_read_time(&time);
                    return rtc_to_unix_timestamp(&time);
                }
                case TIME_TO: { // a1: offset seconds, a2: rtc_time_t *buf
                    if (!sys_user_buffer_ok(a2, sizeof(rtc_time_t), 1)) {
                        return (uint32_t)-1;
                    }
                    rtc_time_t time;
                    rtc_read_time(&time);
                    rtc_convert_timezone(&time, (int)a1);
                    memcpy((void *)a2, &time, sizeof(time));
                    return 0;
                }
                case TIME_SLEEP: { // a1: microseconds
                    if (a1 == 0U) return 0;
                    if (ring3_current_pid() == 0U) {
                        /* Kernel-context caller: keep the TSC busy wait. */
                        if (tsc_freq_hz() == 0U) return (uint32_t)-1;
                        uint64_t deadline = tsc_read() + tsc_cycles_for_us(a1);
                        uint32_t last_tick = pit_ticks();
                        for (;;) {
                            if ((int64_t)(tsc_read() - deadline) >= 0) break;
                            if (pit_ticks() != last_tick) {
                                last_tick = pit_ticks();
                                if (sys_signal_check(frame)) return 0;
                            }
                            __asm__ volatile ("pause");
                        }
                        return 0;
                    }
                    /* Ring 3: park in SLEEPING until the PIT deadline.
                     * sleep_deadline survives the yield so the restarted
                     * syscall observes the expiry itself; the timer only
                     * flips state back to READY. */
                    /* Deliver pending signals before (re)arming the
                     * sleep so a signal wake can abandon it. */
                    if (sys_signal_check(frame)) return 0;
                    uint32_t dl = ring3_sleep_deadline();
                    if (dl == 0U) {
                        /* PIT_FREQUENCY=100 → 1 tick = 10000 µs; round
                         * up so short sleeps still get a full tick. */
                        uint32_t per_tick = 1000000U / PIT_FREQUENCY;
                        uint32_t ticks = a1 / per_tick;
                        if (a1 % per_tick != 0U) ticks++;
                        if (ticks == 0U) ticks = 1U;
                        dl = pit_ticks() + (uint32_t)ticks;
                        ring3_sleep_begin(dl);
                    }
                    if ((int32_t)(pit_ticks() - dl) >= 0) {
                        ring3_sleep_end();
                        return 0;
                    }
                    frame->eip -= 2;
                    struct irq_frame *skframe = ring3_sleep_yield_current(frame);
                    if (skframe == 0) {
                        /* Degenerate: nowhere to divert — restore and
                         * busy-wait the remainder. */
                        frame->eip += 2;
                        ring3_sleep_end();
                        while ((int32_t)(pit_ticks() - dl) < 0) {
                            if (sys_signal_check(frame)) return 0;
                            __asm__ volatile ("pause");
                        }
                        return 0;
                    }
                    syscall_switch_frame = (uint32_t)skframe;
                    return restart;
                }
                default:
                    return (uint32_t)-1;
            }
        case SYS_MEMORY: {
            struct user_mm *mm = ring3_current_mm();
            switch (op) {
                case MEMORY_MALLOC:
                    return (uint32_t)user_alloc(mm, a1);
                case MEMORY_CALLOC:
                    if (a1 != 0U && a2 > 0xFFFFFFFFU / a1) {
                        return 0;
                    }
                    {
                        void *calloc_ptr = user_alloc(mm, a1 * a2);
                        if (calloc_ptr != 0) {
                            memset(calloc_ptr, 0, a1 * a2);
                        }
                        return (uint32_t)calloc_ptr;
                    }
                case MEMORY_REALLOC:
                    return (uint32_t)user_realloc(mm, (void *)a1, a2);
                case MEMORY_FREE:
                    user_free(mm, (void *)a1);
                    return 0;
                default:
                    return (uint32_t)-1;
            }
        }
        case SYS_POWER:
            if (op == PWR_SHUTDOWN) {
                acpi_shutdown();
            } else if (op == PWR_REBOOT) {
                acpi_reboot();
            }
            return 0;
        case SYS_PROCESS:
            switch (op) {
                case PROC_GETPID:
                    return ring3_current_pid();
                case PROC_EXIT: {
                    struct irq_frame *exit_frame = ring3_terminate_current();
                    if (exit_frame != 0) syscall_exit_frame = (uint32_t)exit_frame;
                    return 0;
                }
                case PROC_YIELD:
                    /* A process spinning in a yield loop (e.g. a shell
                     * waiting for a foreground child) never enters a
                     * blocking wait, so this is the only place a
                     * pending fatal/handled signal can be noticed. */
                    if (sys_signal_check(frame)) return 0;
                    syscall_switch_frame = (uint32_t)ring3_yield_current(frame);
                    return 0;
                case PROC_LIST: {
                    if (!sys_user_buffer_ok(a1, a2, 1)) return (uint32_t)-1;
                    uint32_t pids[RING3_PROCESS_COUNT];
                    uint32_t states[RING3_PROCESS_COUNT];
                    uint32_t fg = ring3_foreground_pid_vt((int)ring3_current_vt());
                    uint32_t count = ring3_process_list(pids, states,
                                                        RING3_PROCESS_COUNT);
                    if (a2 < count * 12U) return (uint32_t)-1;
                    for (uint32_t i = 0; i < count; ++i) {
                        uint32_t *rec = (uint32_t *)(a1 + i * 12U);
                        rec[0] = pids[i];
                        rec[1] = states[i];
                        rec[2] = (fg != 0U && pids[i] == fg) ? 1U : 0U;
                    }
                    return count;
                }
                case PROC_SET_FG:
                    if (a1 == 0U) {
                        uint32_t fg = ring3_foreground_pid_vt(
                            (int)ring3_current_vt());
                        return fg != 0U && ring3_set_background(fg) == 0
                               ? 0 : (uint32_t)-1;
                    }
                    /* Snapshot the target vt's screen before the new
                     * foreground owner starts drawing over it. A
                     * self-grant (shell reclaiming after fg==0) keeps
                     * the existing snapshot — the screen still shows
                     * the child's last frame, which is exactly what
                     * the snapshot must NOT capture. */
                    if (a1 != ring3_current_pid()) {
                        vt_screen_save(ring3_pid_vt(a1));
                    }
                    return ring3_set_foreground(a1) == 0 ? 0 : (uint32_t)-1;
                case PROC_EXEC: {
                    char path[SYSFS_PATH_MAX];
                    struct user_mm *exec_mm = ring3_current_mm();
                    if (exec_mm == 0 ||
                        sysfs_resolve_path(exec_mm, a1, path,
                                           sizeof(path)) != 0) {
                        return (uint32_t)-1;
                    }
                    /* Snapshot the caller vt's screen before the child
                     * takes the foreground and clears/draws over it. */
                    vt_screen_save((int)ring3_current_vt());
                    uint8_t *image = (uint8_t *)kmalloc(FAT32_MAX_FILE_SIZE);
                    if (image == 0) return (uint32_t)-1;
                    uint32_t size = 0;
                    int rc = fat32_read_file(path, image, FAT32_MAX_FILE_SIZE,
                                             &size);
                    if (rc == 0) rc = elf_run(image, size);
                    kfree(image);
                    return rc == 0 ? 0U : (uint32_t)-1;
                }
                case PROC_RUN_DEMO: {
                    uint32_t size =
                        (uint32_t)(elf_demo_end - elf_demo_start);
                    vt_screen_save((int)ring3_current_vt());
                    return elf_run(elf_demo_start, size) == 0
                           ? 0U : (uint32_t)-1;
                }
                case PROC_RUN_USERCODE: {
                    struct user_mm *mm = paging_mm_create();
                    if (mm == 0) return (uint32_t)-1;
                    paging_mm_map(mm, (uint32_t)user_entry,
                                  (uint32_t)user_entry,
                                  PAGE_PRESENT | PAGE_USER |
                                  PAGE_BORROWED);
                    if (paging_mm_get_phys(mm, (uint32_t)user_entry) == 0U) {
                        paging_mm_release(mm);
                        return (uint32_t)-1;
                    }
                    vt_screen_save((int)ring3_current_vt());
                    return ring3_schedule_mm(user_entry, mm, 0U, 0U, 1,
                                             (int)ring3_current_vt()) == 0
                           ? 0U : (uint32_t)-1;
                }
                default:
                    return (uint32_t)-1;
            }
        case SYS_FS:
            return sys_fs_dispatch(op, a1, a2, a3);
        case SYS_SIG:
            switch (op) {
                case SIG_KILL:
                    if (ring3_signal_send(a1, a2) != 0) {
                        return (uint32_t)-1;
                    }
                    /* A self-directed signal must take effect inside this
                     * syscall: otherwise `kill <self>` returns to user mode
                     * and the caller keeps running (printing a stray prompt)
                     * until its next blocking wait notices the pending
                     * fatal signal. */
                    if (a1 == ring3_current_pid() &&
                        sys_signal_check(frame)) {
                        return 0;
                    }
                    return 0;
                case SIG_SIGNAL:
                    return ring3_signal_set_handler(a1, a2) == 0 ? 0 : (uint32_t)-1;
                case SIG_RETURN:
                    return ring3_signal_sigreturn(frame);
                default:
                    return (uint32_t)-1;
            }
        default:
            return -1;
    }
}

/* SYS_FS dispatch. fs_lock is taken per-operation around the FAT32
 * calls only — NEVER across a user-memory access. The cli critical
 * section protects the FAT32 scratch globals (g_sector/g_cluster/
 * g_fs) and keeps multi-call ops (fwrite's read-modify-write, chdir's
 * verify) atomic, but cli also masks exceptions' IRQ siblings: an
 * exception that kills the process while the lock is held would leak
 * IF=0 and a stale depth system-wide. User pointers are therefore
 * copied/validated BEFORE fs_lock_enter and results copied back AFTER
 * fs_lock_leave; inside the lock only kernel memory is dereferenced.
 * sys_user_buffer_ok may run either side — it is interrupt-safe
 * (pmm/paging take their own cli windows) — but prefer validating
 * before fs_lock_enter: a permitted-but-unmapped page now triggers
 * ring3_demand_map_page, which allocates and zeroes a page, and that
 * work is cheaper outside the lock. */
static uint32_t sys_fs_dispatch(uint32_t op, uint32_t a1, uint32_t a2,
                                uint32_t a3) {
    struct user_mm *mm = ring3_current_mm();
    int rc;
    switch (op) {
        case FS_OPEN: {
            char input[SYSFS_PATH_MAX];
            if (sys_copy_user_string(a1, input, sizeof(input)) < 0) {
                return (uint32_t)-1;
            }
            char path[SYSFS_PATH_MAX];
            fs_lock_enter();
            rc = sysfs_resolve_copied(mm, input, path, sizeof(path));
            if (rc == 0) rc = sysfs_fopen(mm, path, a2);
            fs_lock_leave();
            return (uint32_t)rc;
        }
        case FS_CLOSE: {
            /* Pure mm state — no FAT32 call, no lock needed. */
            if (mm == 0) return (uint32_t)-1;
            int index = sysfs_fd_index(mm->fs_fds, a1);
            if (index < 0) return (uint32_t)-1;
            memset(&mm->fs_fds[index], 0, sizeof(mm->fs_fds[index]));
            return 0;
        }
        case FS_READ: {
            if (mm == 0) return (uint32_t)-1;
            int index = sysfs_fd_index(mm->fs_fds, a1);
            if (index < 0 || !sys_user_buffer_ok(a2, a3, 1)) {
                return (uint32_t)-1;
            }
            uint8_t *kbuf = 0;
            uint32_t chunk = 0;
            uint32_t off = 0;
            fs_lock_enter();
            rc = sysfs_fread_locked(&mm->fs_fds[index], a3,
                                    &kbuf, &chunk, &off);
            fs_lock_leave();
            if (rc < 0) return (uint32_t)-1;
            if (rc == 0) return 0;
            memcpy((void *)a2, kbuf + off, chunk);
            kfree(kbuf);
            return chunk;
        }
        case FS_WRITE: {
            if (mm == 0) return (uint32_t)-1;
            int index = sysfs_fd_index(mm->fs_fds, a1);
            if (index < 0) return (uint32_t)-1;
            if (mm->fs_fds[index].mode != SYSFS_O_RDWR) {
                return (uint32_t)-1;
            }
            if (a3 == 0U) return 0;
            uint8_t *ubuf =
                sysfs_fwrite_stage(&mm->fs_fds[index], a2, a3);
            if (ubuf == 0) return (uint32_t)-1;
            fs_lock_enter();
            rc = sysfs_fwrite_commit(&mm->fs_fds[index], ubuf, a3);
            fs_lock_leave();
            if (ubuf != (uint8_t *)1) kfree(ubuf);
            return rc < 0 ? (uint32_t)-1 : (uint32_t)rc;
        }
        case FS_UNLINK: {
            char input[SYSFS_PATH_MAX];
            if (sys_copy_user_string(a1, input, sizeof(input)) < 0) {
                return (uint32_t)-1;
            }
            char path[SYSFS_PATH_MAX];
            fs_lock_enter();
            rc = sysfs_resolve_copied(mm, input, path, sizeof(path));
            if (rc == 0) {
                rc = fat32_delete_file(path) == 0 ? 0 : -1;
            }
            fs_lock_leave();
            return rc == 0 ? 0U : (uint32_t)-1;
        }
        case FS_MKDIR: {
            char input[SYSFS_PATH_MAX];
            if (sys_copy_user_string(a1, input, sizeof(input)) < 0) {
                return (uint32_t)-1;
            }
            char path[SYSFS_PATH_MAX];
            fs_lock_enter();
            rc = sysfs_resolve_copied(mm, input, path, sizeof(path));
            if (rc == 0) {
                rc = fat32_make_directory(path) == 0 ? 0 : -1;
            }
            fs_lock_leave();
            return rc == 0 ? 0U : (uint32_t)-1;
        }
        case FS_RMDIR: {
            char input[SYSFS_PATH_MAX];
            if (sys_copy_user_string(a1, input, sizeof(input)) < 0) {
                return (uint32_t)-1;
            }
            char path[SYSFS_PATH_MAX];
            fs_lock_enter();
            rc = sysfs_resolve_copied(mm, input, path, sizeof(path));
            if (rc == 0) {
                rc = fat32_remove_directory(path) == 0 ? 0 : -1;
            }
            fs_lock_leave();
            return rc == 0 ? 0U : (uint32_t)-1;
        }
        case FS_STAT: {
            char input[SYSFS_PATH_MAX];
            if (sys_copy_user_string(a1, input, sizeof(input)) < 0) {
                return (uint32_t)-1;
            }
            char path[SYSFS_PATH_MAX];
            uint32_t size = 0U;
            int is_dir = 0;
            fs_lock_enter();
            rc = sysfs_resolve_copied(mm, input, path, sizeof(path));
            if (rc == 0 &&
                fat32_stat(path, &size, &is_dir) != 0) {
                rc = -1;
            }
            fs_lock_leave();
            if (rc != 0) return (uint32_t)-1;
            return is_dir != 0 ? (uint32_t)-2 : size;
        }
        case FS_GETCWD: {
            /* mm->fs_cwd is per-process kernel state — no FAT32 call
             * and no shared globals, so no lock is needed at all. */
            if (mm == 0 || !sys_user_buffer_ok(a1, a2, 1)) {
                return (uint32_t)-1;
            }
            uint32_t length = strlen(mm->fs_cwd);
            if (length + 1U > a2) return (uint32_t)-1;
            memcpy((void *)a1, mm->fs_cwd, length + 1U);
            return length;
        }
        case FS_CHDIR: {
            char input[SYSFS_PATH_MAX];
            if (sys_copy_user_string(a1, input, sizeof(input)) < 0 ||
                mm == 0) {
                return (uint32_t)-1;
            }
            char path[SYSFS_PATH_MAX];
            fs_lock_enter();
            rc = sysfs_resolve_copied(mm, input, path, sizeof(path));
            if (rc == 0 && fat32_list_directory(path, 0) != 0) {
                rc = -1;
            }
            if (rc == 0) {
                /* `path` is the resolved absolute normalized form;
                 * store it as this process's cwd. */
                uint32_t length = strlen(path);
                if (length + 1U > sizeof(mm->fs_cwd)) {
                    rc = -1;
                } else {
                    memcpy(mm->fs_cwd, path, length + 1U);
                }
            }
            fs_lock_leave();
            return rc == 0 ? 0U : (uint32_t)-1;
        }
        case FS_RENAME: {
            char in_old[SYSFS_PATH_MAX];
            char in_new[SYSFS_PATH_MAX];
            if (sys_copy_user_string(a1, in_old, sizeof(in_old)) < 0 ||
                sys_copy_user_string(a2, in_new, sizeof(in_new)) < 0) {
                return (uint32_t)-1;
            }
            char old_path[SYSFS_PATH_MAX];
            char new_path[SYSFS_PATH_MAX];
            fs_lock_enter();
            rc = sysfs_resolve_copied(mm, in_old, old_path,
                                      sizeof(old_path));
            if (rc == 0) {
                rc = sysfs_resolve_copied(mm, in_new, new_path,
                                          sizeof(new_path));
            }
            if (rc == 0) {
                rc = fat32_move(old_path, new_path) == 0 ? 0 : -1;
            }
            fs_lock_leave();
            return rc == 0 ? 0U : (uint32_t)-1;
        }
        case FS_READDIR: {
            char input[SYSFS_PATH_MAX];
            if (sys_copy_user_string(a1, input, sizeof(input)) < 0 ||
                !sys_user_buffer_ok(a2, a3, 1)) {
                return (uint32_t)-1;
            }
            char path[SYSFS_PATH_MAX];
            char *kbuf = 0;
            uint32_t dlen = 0;
            fs_lock_enter();
            rc = sysfs_resolve_copied(mm, input, path, sizeof(path));
            if (rc == 0) {
                kbuf = (char *)kmalloc(4096);
                if (kbuf == 0) {
                    rc = -1;
                } else {
                    sysfs_readdir_ctx.buf = kbuf;
                    sysfs_readdir_ctx.len = 0;
                    sysfs_readdir_ctx.cap = 4096;
                    rc = fat32_list_directory(path, sysfs_readdir_cb);
                    dlen = sysfs_readdir_ctx.len;
                }
            }
            fs_lock_leave();
            /* kbuf/dlen were captured under the lock: sysfs_readdir_ctx
             * is shared global state another process may reuse as soon
             * as interrupts are back on. */
            if (rc != 0) {
                if (kbuf != 0) kfree(kbuf);
                return (uint32_t)-1;
            }
            uint32_t copy = dlen < a3 ? dlen : a3;
            if (copy > 0) {
                memcpy((void *)a2, kbuf, copy);
            }
            kfree(kbuf);
            return copy;
        }
        default:
            return (uint32_t)-1;
    }
}

uint32_t sys_call(uint32_t klass, uint32_t op,
                  uint32_t arg1, uint32_t arg2, uint32_t arg3) {
    uint32_t res = 0;

    __asm__ volatile (
        "int $0x80"
        : "=a"(res)
        : "a"(((klass & 0xFFU) << 8) | (op & 0xFFU)),
          "c"(arg1), "d"(arg2), "S"(arg3)
        : "memory"
    );

    return res;
}

void *sys_malloc(uint32_t size) {
    return (void *)sys_call(SYS_MEMORY, MEMORY_MALLOC, size, 0, 0);
}

void *sys_calloc(uint32_t nmemb, uint32_t size) {
    return (void *)sys_call(SYS_MEMORY, MEMORY_CALLOC, nmemb, size, 0);
}

void *sys_realloc(void *ptr, uint32_t size) {
    return (void *)sys_call(SYS_MEMORY, MEMORY_REALLOC, (uint32_t)ptr, size, 0);
}

void sys_free(void *ptr) {
    sys_call(SYS_MEMORY, MEMORY_FREE, (uint32_t)ptr, 0, 0);
}

void sys_shutdown(void) {
    sys_call(SYS_POWER, PWR_SHUTDOWN, 0, 0, 0);
}

void sys_reboot(void) {
    sys_call(SYS_POWER, PWR_REBOOT, 0, 0, 0);
}

uint32_t sys_getpid(void) {
    return sys_call(SYS_PROCESS, PROC_GETPID, 0, 0, 0);
}