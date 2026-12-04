#ifndef _FS_LOCK_H
#define _FS_LOCK_H

/* FAT32/ATA keep per-operation scratch state in globals (g_sector,
 * g_cluster, g_fs) plus the shared g_cwd and the syscall fd table. A
 * timer IRQ can preempt any FAT32 call and switch to another process
 * that re-enters the filesystem, so every public fat32_* entry point
 * (and the SYS_FS dispatch) runs inside this depth-counted cli
 * critical section: the outermost enter disables interrupts for the
 * whole operation, nested calls share it, and leave restores IF only
 * when the outermost exits.
 *
 * INVARIANT: never dereference a user pointer between enter and
 * leave. cli masks maskable IRQs but NOT exceptions — a #PF/#GP that
 * kills the process while the lock is held would skip leave, leaking
 * IF=0 and a stale depth system-wide (fake hang). sys_fs_dispatch
 * therefore copies user paths/data into kernel buffers BEFORE enter
 * and copies results back AFTER leave. */
void fs_lock_enter(void);
void fs_lock_leave(void);

#endif
