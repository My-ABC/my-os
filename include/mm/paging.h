#ifndef _PAGING_H
#define _PAGING_H

#include "stdint.h"

// 页大小（4KB）
#define PAGE_SIZE 4096

// 低 3GB 为用户地址空间，高 1GB 为内核地址空间
#define USER_SPACE_END 0xC0000000U
#define KERNEL_SPACE_BASE USER_SPACE_END

// 页目录和页表的索引位数
#define PD_INDEX_BITS 9
#define PT_INDEX_BITS 12

// 页目录项数量（1024）
#define PD_ENTRIES 512

// 页表项数量（1024）
#define PT_ENTRIES 512

/*
 * PAE 64-bit entries.  The kernel remains 32-bit, and PMM exposes only the
 * 36-bit physical addresses; the allocator enforces a 64 GiB ceiling.
 */
struct page_directory_entry {
    uint64_t value;
} __attribute__((aligned(8)));

struct page_table_entry {
    uint64_t value;
} __attribute__((aligned(8)));

struct page_directory_pointer {
    uint64_t entries[4];
} __attribute__((aligned(32)));

struct page_directory {
    struct page_directory_entry entries[PT_ENTRIES];
} __attribute__((aligned(PAGE_SIZE)));

struct page_table {
    struct page_table_entry entries[PT_ENTRIES];
} __attribute__((aligned(PAGE_SIZE)));

#define PAE_PRESENT       (1ULL << 0)
#define PAE_WRITABLE      (1ULL << 1)
#define PAE_USER          (1ULL << 2)
#define PAE_ACCESSED      (1ULL << 5)
#define PAE_DIRTY         (1ULL << 6)
#define PAE_PAGE_SIZE     (1ULL << 7)
#define PAE_NX            (1ULL << 63)

// 分页标志
#define PAGE_PRESENT    0x01    // 页存在
#define PAGE_WRITABLE   0x02    // 页可写
#define PAGE_USER       0x04    // 用户态可访问
#define PAGE_GLOBAL     0x100   // 全局页
#define PAGE_BORROWED   0x200   // 内核借出的页：mm_release 不回收物理页
#define PAGE_NX         0x400   // 用户页不可执行（映射为 PAE_NX）

// 对齐到页边界
#define PAGE_ALIGN(addr) (((addr) + PAGE_SIZE - 1) & ~(PAGE_SIZE - 1))

// 初始化分页
void paging_init(void);

/* Arm user-page NX enforcement: paging_mm_map only emits PAE_NX once
 * this has been called (i.e. after cpu_enable_nxe() succeeded). Without
 * EFER.NXE the PTE bit 63 is reserved and would fault every access. */
void paging_user_nx_enable(void);

// 启用分页（汇编接口）
extern void paging_enable(uint32_t page_dir_addr);
/* One-page, single-slot kernel window. Do not nest; unmap before reuse.
   Interrupts are disabled while the slot is mapped to prevent preemption. */
void *paging_map_physical(uint64_t physical_addr);
void paging_unmap_physical(void);

// 获取页目录地址
uint32_t paging_get_page_directory(void);

// 映射虚拟地址到物理地址；返回 1 成功，0 失败（页表分配失败、
// 物理地址越界、PTE 已被占用等）
int paging_map_page(uint32_t virtual_addr, uint64_t physical_addr, uint32_t flags);

// 解除页映射
void paging_unmap_page(uint32_t virtual_addr);

// 获取虚拟页对应的物理地址；未映射时返回 0
uint64_t paging_get_page_physical(uint32_t virtual_addr);

// 刷新TLB
void paging_flush_tlb(uint32_t virtual_addr);

// 判断虚拟地址是否属于用户空间
uint32_t paging_is_user_address(uint32_t virtual_addr);

/* ---- per-process user address spaces ----
 * Each user_mm owns a private PDPT[0]->PD chain covering the low 1 GiB of
 * user space; PDPT[3] is shared with the kernel page directory so the
 * kernel half (including the KMAP window) is identical in every space.
 * Table edits go through the KMAP window and do not depend on the
 * currently loaded CR3. */
#define USER_MM_MAX          8U
#define USER_MM_SPACE_LIMIT  0x40000000U  /* PDPT[0] covers 0..1 GiB */

/* Per-process user heap virtual address range — an address-space
 * layout constant, not a syscall ABI detail. */
#define USER_HEAP_START 0x01000000U
#define USER_HEAP_END   0x40000000U

/* Kernel-side user-heap block metadata. The node lives in kernel
 * memory (kmalloc), never in the user pages it describes, so a
 * ring3 process cannot forge links or sizes that the allocator would
 * then dereference. `start_addr`/`pages` describe the VA range;
 * `size` is the last requested byte count; `free` marks reusable
 * blocks whose pages are all unmapped until reallocated. */
struct user_heap_node {
    uint32_t start_addr;
    uint32_t pages;
    uint32_t size;
    uint32_t free;
    struct user_heap_node *next;
    struct user_heap_node *free_next;
};

/* Per-process filesystem state. Fd entries hold only a resolved
 * absolute path plus a byte offset — there is no kernel file handle —
 * so "closing" an fd is just clearing the slot. The cwd is an
 * absolute normalized path; relative-path resolution must use the
 * calling process's own copy, never a global. */
#define USER_FS_MAX_FDS   8U
#define USER_FS_PATH_MAX  128U

struct user_fs_fd {
    uint8_t used;
    uint8_t mode;
    uint32_t offset;
    char path[USER_FS_PATH_MAX];
};

struct user_mm {
    uint32_t slot;
    uint32_t pdpt_phys;   /* value to load into CR3 */
    /* Per-process user-heap metadata. The heap lives in this mm's
     * private address space, so the allocation list and bump pointer
     * must be per-mm: a global list would let one process's free()
     * publish state that is meaningless under another process's CR3. */
    uint32_t user_heap_next;
    struct user_heap_node *heap_list;
    struct user_heap_node *free_list;
    char fs_cwd[USER_FS_PATH_MAX];
    struct user_fs_fd fs_fds[USER_FS_MAX_FDS];
};

struct user_mm *paging_mm_create(void);
void paging_mm_release(struct user_mm *mm);
/* Returns 1 when the user mapping was installed, 0 on invalid input,
 * page-table allocation failure, or an already-mapped virtual address. */
int paging_mm_map(struct user_mm *mm, uint32_t virtual_addr,
                  uint64_t physical_addr, uint32_t flags);
void paging_mm_unmap(struct user_mm *mm, uint32_t virtual_addr);
uint64_t paging_mm_get_phys(struct user_mm *mm, uint32_t virtual_addr);
uint64_t paging_mm_get_pte(struct user_mm *mm, uint32_t virtual_addr);

/* Load a new CR3 and return the previously active one. Loading CR3
 * flushes non-global TLB entries. */
uint32_t paging_switch_cr3(uint32_t phys);
uint32_t paging_kernel_cr3(void);

#endif