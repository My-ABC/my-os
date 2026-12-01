#include "test_support.h"

#include <stdint.h>
#include <stddef.h>
#include <sys/mman.h>

/* paging stubs emulate the kernel direct map: a fixed VA window is
 * backed by host memory; phys backing pages are allocated on demand. */

#define KVA_BASE 0xC0000000U
#define MMAP_BASE 0x60000000U
#define MMAP_SIZE 0xA0000000U   /* covers 0x60000000-0xFFFFFFFF */
#define PHYS_BACKING 0x70000000U

static uint8_t *kva_window;

struct map_ent { uint32_t va_page; uint64_t phys_page; };
static struct map_ent maps[256];
static int map_count;

static int phys_backed(uint64_t phys_page);
static uint8_t *phys_ptr(uint64_t phys_page);

int paging_map_page(uint32_t virtual_addr, uint64_t physical_addr,
                    uint32_t flags) {
    (void)flags;
    virtual_addr &= ~0xFFFU;
    physical_addr &= 0xFFFFFFFFFFFFF000ULL;
    /* refuse to overwrite a live PTE, like the real implementation */
    for (int i = 0; i < map_count; ++i)
        if (maps[i].va_page == virtual_addr) return 0;
    if (map_count >= 256) return 0;
    if (!phys_backed(physical_addr)) return 0;
    maps[map_count].va_page = virtual_addr;
    maps[map_count].phys_page = physical_addr;
    ++map_count;
    /* materialize the VA page with a copy of the phys contents */
    uint8_t *dst = (uint8_t *)(uintptr_t)(virtual_addr);
    const uint8_t *src = phys_ptr(physical_addr);
    for (uint32_t i = 0; i < 4096; ++i) dst[i] = src[i];
    return 1;
}

uint64_t paging_get_page_physical(uint32_t virtual_addr) {
    uint32_t page = virtual_addr & ~0xFFFU;
    for (int i = 0; i < map_count; ++i)
        if (maps[i].va_page == page)
            return maps[i].phys_page | (virtual_addr & 0xFFFU);
    return 0;
}

void paging_unmap_page(uint32_t virtual_addr) {
    uint32_t page = virtual_addr & ~0xFFFU;
    for (int i = 0; i < map_count; ++i) {
        if (maps[i].va_page == page) {
            maps[i] = maps[--map_count];
            return;
        }
    }
}

/* phys backing store: sparse pages keyed by phys page number */
#define MAX_PHYS_PAGES 64
static struct { uint64_t page; uint8_t *data; } phys_pages[MAX_PHYS_PAGES];
static int phys_page_count;

static int phys_backed(uint64_t phys_page) {
    for (int i = 0; i < phys_page_count; ++i)
        if (phys_pages[i].page == phys_page) return 1;
    if (phys_page_count >= MAX_PHYS_PAGES) return 0;
    phys_pages[phys_page_count].page = phys_page;
    phys_pages[phys_page_count].data =
        (uint8_t *)PHYS_BACKING + phys_page_count * 4096;
    for (uint32_t i = 0; i < 4096; ++i)
        phys_pages[phys_page_count].data[i] = 0;
    ++phys_page_count;
    return 1;
}
static uint8_t *phys_ptr(uint64_t phys_page) {
    for (int i = 0; i < phys_page_count; ++i)
        if (phys_pages[i].page == phys_page) return phys_pages[i].data;
    return 0;
}
static void phys_write(uint64_t phys_addr, const void *src, uint32_t len) {
    uint64_t page = phys_addr & 0xFFFFFFFFFFFFF000ULL;
    if (!phys_backed(page)) return;
    uint8_t *d = phys_ptr(page);
    const uint8_t *s = (const uint8_t *)src;
    for (uint32_t i = 0; i < len; ++i)
        d[(phys_addr & 0xFFFU) + i] = s[i];
}

/* port I/O + serial stubs */
void outb(uint16_t port, uint8_t val) { (void)port; (void)val; }
uint8_t inb(uint16_t port) { (void)port; return 0; }
void outw(uint16_t port, uint16_t val) { (void)port; (void)val; }
uint16_t inw(uint16_t port) { (void)port; return 0; }
void outl(uint16_t port, uint32_t val) { (void)port; (void)val; }
uint32_t inl(uint16_t port) { (void)port; return 0; }
void serial_putchar(char c) { (void)c; }
void serial_print(const char *str) { (void)str; }
void serial_print_dec(uint32_t num) { (void)num; }
void serial_print_hex(uint32_t num) { (void)num; }
void serial_flush(void) {}

#include "../../src/drivers/acpi.c"

static void put32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24);
}

/* build a minimal SDT at a phys address; returns table length used */
static void build_sdt(uint64_t phys, const char *sig, uint32_t length) {
    uint8_t hdr[64];
    for (size_t i = 0; i < sizeof(hdr); ++i) hdr[i] = 0;
    hdr[0] = sig[0]; hdr[1] = sig[1]; hdr[2] = sig[2]; hdr[3] = sig[3];
    put32(hdr + 4, length);
    phys_write(phys, hdr, sizeof(hdr));
}

int main(void) {
    /* Reserve 0x60000000-0xFFFFFFFF: the emulated kernel direct map
     * (0xC0000000+) plus a phys backing area at 0x70000000. */
    kva_window = (uint8_t *)MMAP_BASE;
    void *mapped = mmap(kva_window, MMAP_SIZE,
                        PROT_READ | PROT_WRITE,
                        MAP_PRIVATE | MAP_FIXED | MAP_ANONYMOUS, -1, 0);
    if (mapped != kva_window) {
        printf("FAIL: cannot reserve VA window for ACPI test\n");
        return 1;
    }

    /* case 1: table header page pre-mapped (acpi_map_table's own first
     * step), then the page walk revisits it — must succeed. Table
     * spans two pages. */
    build_sdt(0x01000000ULL, "TEST", 0x1200U);
    struct sdt_header *t = acpi_map_table(0x01000000U);
    check(t != NULL, "multi-page table maps when header page revisited");
    check(t != NULL && t->length == 0x1200U, "table header readable");
    /* second call: every page already mapped — pure reuse path */
    t = acpi_map_table(0x01000000U);
    check(t != NULL, "re-mapping an already mapped table succeeds");

    /* case 2: conflicting existing mapping (same VA, different phys)
     * must still be refused, not silently accepted */
    build_sdt(0x01002000ULL, "TST2", 0x40U);
    uint32_t va = KVA_BASE + (0x01002000U - 0x00100000U);
    uint32_t va_page = va & ~0xFFFU;
    /* occupy va_page with a mapping to a DIFFERENT physical page */
    check(paging_map_page(va_page, 0x02000000ULL,
                          PAGE_PRESENT | PAGE_WRITABLE) == 1,
          "conflicting PTE planted for negative test");
    check(acpi_map_table(0x01002000U) == NULL,
          "table behind a conflicting mapping is rejected");
    /* the planted mapping itself is untouched */
    check(paging_get_page_physical(va_page) == 0x02000000ULL,
          "conflicting mapping left intact");

    /* case 3: phys+length reaching the 4 GiB edge — the 64-bit walk
     * must terminate (no uint32 wrap) and map only valid pages */
    build_sdt(0x3FFE0000ULL, "EDGE", 0x1000U);
    t = acpi_map_table(0x3FFE0000U);
    check(t != NULL && t->length == 0x1000U,
          "table near top of direct map succeeds");
    /* one page past the direct-map ceiling must fail cleanly.
     * VA = 0xC0000000 + (phys - 1 MiB) must stay <= 0xFFFFFFFF, i.e.
     * phys <= ~0x40FFFFFF; 0x50000000 is beyond that. */
    build_sdt(0x50000000ULL, "EDGE", 0x1000U);
    check(acpi_map_table(0x50000000U) == NULL,
          "table beyond direct-map ceiling rejected without wrap");
    /* phys+length == exactly 4 GiB: last page start 0xFFFFF000 */
    build_sdt(0xFFFFF000ULL, "TOP", 0x1000U);
    check(acpi_map_table(0xFFFFF000U) == NULL,
          "4 GiB boundary table rejected (VA would wrap)");

    return finish_test_suite("ACPI table mapping tests");
}
