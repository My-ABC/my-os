#include "test_support.h"

#include <stdint.h>

#include "../../src/fs/fat32_name.c"
#include "../../src/fs/fat32_dir.c"
#include "../../src/fs/fat32_core.c"
#include "../../src/fs/fat32.c"
#include "../../src/lib/string.c"

/* ---- host stubs ---- */

#define DISK_SECTORS 64U
#define SECTOR_SIZE 512U

static uint8_t disk_img[DISK_SECTORS * SECTOR_SIZE];

/* Fault injection:
 *  mode 1: fail primary-FAT writes that commit a cluster link
 *  mode 2: fail backup-FAT  writes that commit a cluster link
 *  mode 3: like mode 1, plus fail EVERY subsequent write (cleanup
 *          included) to model a persistent I/O failure.
 *  mode 4: fail one backup-FAT EOC write, then allow rollback/retry.
 *  mode 5: fail a backup-FAT EOC write and all following writes, so
 *          rollback itself fails.
 * A "link commit" is a changed FAT dword whose new value is a real
 * cluster index (2..0x0FFFFFF7); EOC (0x0FFFFFFF) and FREE (0) marks
 * from allocate/free are not links. */
static int inject_mode;
static int fail_all;
static int eoc_failure_injected;

int ata_read_sectors(uint32_t lba, uint32_t count, void *buffer) {
    if ((uint64_t)lba + count > DISK_SECTORS) return -1;
    memcpy(buffer, disk_img + (uint64_t)lba * SECTOR_SIZE,
           (size_t)count * SECTOR_SIZE);
    return 0;
}

static int sector_has_link_commit(uint32_t lba, const uint8_t *src) {
    const uint8_t *old = disk_img + (uint64_t)lba * SECTOR_SIZE;
    for (uint32_t i = 0; i < SECTOR_SIZE; i += 4U) {
        uint32_t old_v, new_v;
        memcpy(&old_v, old + i, 4U);
        memcpy(&new_v, src + i, 4U);
        if (new_v != old_v && new_v >= 2U && new_v <= 0x0FFFFFF7U) {
            return 1;
        }
    }
    return 0;
}

static int sector_has_eoc_commit(uint32_t lba, const uint8_t *src) {
    const uint8_t *old = disk_img + (uint64_t)lba * SECTOR_SIZE;
    for (uint32_t i = 0; i < SECTOR_SIZE; i += 4U) {
        uint32_t old_v, new_v;
        memcpy(&old_v, old + i, 4U);
        memcpy(&new_v, src + i, 4U);
        if (new_v != old_v && new_v == 0x0FFFFFFFU) return 1;
    }
    return 0;
}

int ata_write_sectors(uint32_t lba, uint32_t count, const void *buffer) {
    const uint8_t *src = buffer;
    if (fail_all) return -1;
    if (inject_mode != 0 && count == 1U && lba >= 1U && lba < 9U) {
        int is_primary = lba < 5U;
        if ((inject_mode == 4 || inject_mode == 5) && !is_primary &&
            !eoc_failure_injected && sector_has_eoc_commit(lba, src)) {
            eoc_failure_injected = 1;
            if (inject_mode == 5) fail_all = 1;
            return -1;
        }
        int want_fail = ((inject_mode == 1 || inject_mode == 3) && is_primary) ||
                        (inject_mode == 2 && !is_primary);
        if (want_fail && sector_has_link_commit(lba, src)) {
            if (inject_mode == 3) fail_all = 1;
            return -1;
        }
    }
    if ((uint64_t)lba + count > DISK_SECTORS) return -1;
    memcpy(disk_img + (uint64_t)lba * SECTOR_SIZE, src,
           (size_t)count * SECTOR_SIZE);
    return 0;
}

uint32_t ata_sector_count(void) { return DISK_SECTORS; }

static uint8_t heap_arena[1U << 20];
static size_t heap_used;
void *kmalloc(size_t size) {
    void *p = heap_arena + heap_used;
    heap_used += (size + 15U) & ~15U;
    return p;
}
void kfree(void *ptr) { (void)ptr; }

void fs_lock_enter(void) {}
void fs_lock_leave(void) {}

void serial_putchar(char c) { (void)c; }
void serial_print(const char *str) { (void)str; }
void serial_print_dec(uint32_t num) { (void)num; }
void serial_print_hex(uint32_t num) { (void)num; }

/* ---- FAT32 image helpers ---- */

static void put16(uint8_t *p, uint16_t v) {
    p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8);
}
static void put32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24);
}
static uint32_t get32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

/* Layout: LBA0 boot sector ("FAT" sig -> partition_lba 0),
 * FAT1 = LBA1-4, FAT2 = LBA5-8, data starts LBA9.
 * cluster2 = root dir, cluster3 = TEST.TXT (512 bytes of 'A'). */
static void fat_entry_set(int fat_lba, uint32_t cluster, uint32_t value) {
    put32(disk_img + (uint64_t)fat_lba * SECTOR_SIZE + cluster * 4U, value);
}
static uint32_t fat_entry_get(int fat_lba, uint32_t cluster) {
    return get32(disk_img + (uint64_t)fat_lba * SECTOR_SIZE + cluster * 4U);
}

static void init_disk(void) {
    memset(disk_img, 0, sizeof(disk_img));
    uint8_t *bpb = disk_img;
    bpb[0] = 0xEB; bpb[1] = 0x3C; bpb[2] = 0x90;
    memcpy(bpb + 3, "MYOS    ", 8);
    put16(bpb + 11, 512);
    bpb[13] = 1;                    /* sectors per cluster */
    put16(bpb + 14, 1);             /* reserved sectors */
    bpb[16] = 2;                    /* number of FATs */
    put16(bpb + 17, 0);             /* root entries (FAT32: 0) */
    put16(bpb + 19, 0);             /* total16 = 0 -> use total32 */
    bpb[21] = 0xF8;
    put16(bpb + 22, 0);
    put16(bpb + 24, 0);
    put32(bpb + 28, 0);             /* hidden */
    put32(bpb + 32, DISK_SECTORS);  /* total32 */
    put32(bpb + 36, 4);             /* sectors per FAT */
    put16(bpb + 42, 0);
    put32(bpb + 44, 2);             /* root cluster */
    memcpy(bpb + 82, "FAT", 3);
    bpb[510] = 0x55; bpb[511] = 0xAA;

    for (int fat = 0; fat < 2; ++fat) {
        int base = 1 + fat * 4;
        fat_entry_set(base, 0, 0x0FFFFFF8U);
        fat_entry_set(base, 1, 0x0FFFFFFFU);
        fat_entry_set(base, 2, 0x0FFFFFFFU);  /* root dir */
        fat_entry_set(base, 3, 0x0FFFFFFFU);  /* TEST.TXT data */
    }

    /* root directory entry in cluster 2 -> data LBA 9 */
    uint8_t *de = disk_img + 9U * SECTOR_SIZE;
    memcpy(de, "TEST    TXT", 11);
    de[11] = 0x20;
    de[20] = 0; de[21] = 0;          /* cluster high */
    de[26] = 3; de[27] = 0;          /* cluster low  */
    put32(de + 28, 512);             /* size         */

    memset(disk_img + 10U * SECTOR_SIZE, 'A', SECTOR_SIZE);

    inject_mode = 0;
    fail_all = 0;
    eoc_failure_injected = 0;
    heap_used = 0;
    check(fat32_init() == 0, "FAT32 test image mounts");
}

static int file_size_of(const char *path) {
    uint32_t size = 0;
    int is_dir = 0;
    if (fat32_stat(path, &size, &is_dir) != 0) return -1;
    return (int)size;
}

static int file_content_ok(const char *path, uint8_t expect, int size) {
    static uint8_t buf[2048];
    uint32_t got = 0;
    int rc = fat32_read_file(path, buf, (uint32_t)size, &got);
    int ok = rc == 0 && (int)got == size;
    for (int i = 0; ok && i < size; ++i) ok = buf[i] == expect;
    return ok;
}

/* clusters 2..10 in both FATs must be FREE except the in-use ones */
static int fat_entries_all_free_except(int fat_lba, uint32_t keep1,
                                       uint32_t keep2) {
    for (uint32_t c = 4U; c <= 10U; ++c) {
        uint32_t v = fat_entry_get(fat_lba, c);
        if (c == keep1 || c == keep2) {
            if (v != 0x0FFFFFFFU && v != 0U) return 0;
        } else if (v != 0U) {
            return 0;
        }
    }
    return 1;
}

int main(void) {
    uint8_t payload[1024];
    memset(payload, 'B', sizeof(payload));

    /* baseline: multi-cluster overwrite works and links 4->5 */
    init_disk();
    inject_mode = 0;
    check(fat32_write_file("/TEST.TXT", payload, sizeof(payload)) == 0,
          "baseline two-cluster overwrite succeeds");
    check(file_size_of("/TEST.TXT") == 1024, "file grew to 1024 bytes");
    check(fat_entry_get(1, 4) == 5 && fat_entry_get(1, 5) == 0x0FFFFFFFU,
          "primary FAT links cluster 4 -> 5");
    check(fat_entry_get(5, 4) == 5 && fat_entry_get(5, 5) == 0x0FFFFFFFU,
          "backup FAT links cluster 4 -> 5");

    /* A failed EOC candidate is rolled back; the next allocation may
     * later reuse it while completing the new chain. */
    init_disk();
    inject_mode = 4;
    check(fat32_write_file("/TEST.TXT", payload, sizeof(payload)) == 0,
          "backup EOC failure is rolled back and allocation retries");
    check(fat_entry_get(1, 5) == 4U &&
              fat_entry_get(1, 4) == 0x0FFFFFFFU,
          "retried allocation reuses the rolled-back cluster in the chain");
    check(fat_entry_get(5, 5) == 4U &&
              fat_entry_get(5, 4) == 0x0FFFFFFFU,
          "primary and backup FATs contain the same complete chain");
    check(file_size_of("/TEST.TXT") == 1024 &&
              file_content_ok("/TEST.TXT", 'B', 1024),
          "file write succeeds with intact content after recovered failure");

    /* Primary FAT link write fails -> `next` must not leak. */
    init_disk();
    inject_mode = 1;
    check(fat32_write_file("/TEST.TXT", payload, sizeof(payload)) != 0,
          "primary-link failure aborts the write");
    check(file_size_of("/TEST.TXT") == 512, "old file size preserved");
    check(file_content_ok("/TEST.TXT", 'A', 512),
          "old file content still readable");
    check(fat_entry_get(1, 4) == 0U && fat_entry_get(1, 5) == 0U,
          "primary FAT: clusters 4 and 5 released (no orphan)");
    check(fat_entry_get(5, 4) == 0U && fat_entry_get(5, 5) == 0U,
          "backup FAT: clusters 4 and 5 released");
    check(fat_entries_all_free_except(1, 2, 3) &&
              fat_entries_all_free_except(5, 2, 3),
          "no other clusters leaked in either FAT");

    /* Backup FAT link write fails after primary commit -> cleanup must
     * still release the whole chain from the primary FAT. */
    init_disk();
    inject_mode = 2;
    check(fat32_write_file("/TEST.TXT", payload, sizeof(payload)) != 0,
          "backup-link failure aborts the write");
    check(file_size_of("/TEST.TXT") == 512, "old file size preserved (B)");
    check(file_content_ok("/TEST.TXT", 'A', 512),
          "old file content still readable (B)");
    check(fat_entry_get(1, 4) == 0U && fat_entry_get(1, 5) == 0U &&
              fat_entry_get(5, 4) == 0U && fat_entry_get(5, 5) == 0U,
          "both FATs fully released despite half-committed link");

    /* Persistent failure — link fails AND every cleanup
     * write fails. The write must still report failure and the old
     * file must survive; the allocated clusters are documented to
     * remain marked (recovery impossible without working I/O). */
    init_disk();
    inject_mode = 3;
    check(fat32_write_file("/TEST.TXT", payload, sizeof(payload)) != 0,
          "persistent failure still reports write error");
    check(file_size_of("/TEST.TXT") == 512,
          "old file size preserved under I/O failure");
    check(file_content_ok("/TEST.TXT", 'A', 512),
          "old file content still readable under I/O failure");
    printf("NOTE: persistent I/O failure leaves clusters 4,5 marked "
           "allocated (FAT1[4]=0x%08x FAT1[5]=0x%08x) — documented "
           "limitation, no silent success was reported\n",
           fat_entry_get(1, 4), fat_entry_get(1, 5));
    check(fat_entry_get(1, 4) == 0x0FFFFFFFU &&
              fat_entry_get(1, 5) == 0x0FFFFFFFU,
          "persistent failure leaves clusters marked (documented)");

    /* The EOC backup write fails and cleanup also fails.
     * The allocator must stop and report failure, not silently use a
     * later cluster while leaving this candidate allocated. */
    init_disk();
    inject_mode = 5;
    check(fat32_write_file("/TEST.TXT", payload, sizeof(payload)) != 0,
          "failed EOC rollback aborts allocation");
    check(file_size_of("/TEST.TXT") == 512 &&
              file_content_ok("/TEST.TXT", 'A', 512),
          "old file survives failed EOC rollback");
    check(fat_entry_get(1, 4) == 0x0FFFFFFFU &&
              fat_entry_get(5, 4) == 0U,
          "unrecoverable partial EOC state is visible in the FAT copies");

    return finish_test_suite("FAT32 cluster-link failure tests");
}
