#ifndef _CONSTANT_H
#define _CONSTANT_H

/* 语言级常量 */
#define true  1
#define false 0

#ifndef NULL
#define NULL ((void*)0)
#endif

/* 通用内存布局：低 3GB 用户空间，高 1GB 内核空间 */
#define KERNEL_PHYS_BASE  0x00100000U
#define KERNEL_VIRT_BASE  0xC0000000U
#define USER_SPACE_END    KERNEL_VIRT_BASE
#define KERNEL_SPACE_BASE KERNEL_VIRT_BASE

/* 页大小（4KB） */
#define PAGE_SIZE 4096U

/* 内核高半区内存布局：堆 -> FB 区 -> KMAP 临时映射窗口 */
#define KERNEL_HEAP_START  0xD0000000U
#define KERNEL_HEAP_END    0xE0000000U   /* 堆止点 = FB 区起点 */
#define KMAP_BASE          0xF0000000U   /* FB 区止点 = KMAP 起点 */

#endif
