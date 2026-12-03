#include "cpu.h"
#include "serial.h"

#define CPUID_MAX_EXTENDED_LEAF   0x80000000U
#define CPUID_NX_LEAF             0x80000001U
#define CPUID_NX_FEATURE_EDX_BIT  20U

#define MSR_EFER                  0xC0000080U
#define EFER_NXE                  (1U << 11)

static uint32_t cpu_cpuid(uint32_t leaf, uint32_t subleaf,
                          uint32_t *eax, uint32_t *ebx,
                          uint32_t *ecx, uint32_t *edx) {
    __asm__ volatile(
        "cpuid"
        : "=a"(*eax), "=b"(*ebx), "=c"(*ecx), "=d"(*edx)
        : "a"(leaf), "c"(subleaf));
    return *eax;
}

static uint64_t cpu_read_msr(uint32_t msr) {
    uint32_t lo, hi;
    __asm__ volatile(
        "rdmsr"
        : "=a"(lo), "=d"(hi)
        : "c"(msr));
    return ((uint64_t)hi << 32) | lo;
}

static void cpu_write_msr(uint32_t msr, uint64_t value) {
    __asm__ volatile(
        "wrmsr"
        :
        : "c"(msr), "a"((uint32_t)value), "d"((uint32_t)(value >> 32)));
}

int cpu_has_nx(void) {
    uint32_t eax, ebx, ecx, edx;
    cpu_cpuid(CPUID_MAX_EXTENDED_LEAF, 0U, &eax, &ebx, &ecx, &edx);
    if (eax < CPUID_NX_LEAF) {
        return 0;
    }
    cpu_cpuid(CPUID_NX_LEAF, 0U, &eax, &ebx, &ecx, &edx);
    return (edx & (1U << CPUID_NX_FEATURE_EDX_BIT)) != 0U;
}

int cpu_enable_nxe(void) {
    if (!cpu_has_nx()) {
        serial_print("[CPU] NX not supported by CPUID.80000001H:EDX[20]\n");
        return 0;
    }
    uint64_t efer = cpu_read_msr(MSR_EFER);
    if ((efer & EFER_NXE) == 0U) {
        cpu_write_msr(MSR_EFER, efer | EFER_NXE);
    }
    serial_print("[CPU] NX supported; EFER.NXE enabled\n");
    return 1;
}
