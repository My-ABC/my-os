#ifndef ARCH_X86_CPU_H
#define ARCH_X86_CPU_H

/* Returns 1 when the CPU reports NX support via
 * CPUID.80000001H:EDX[20] (PAE_NX capable). */
int cpu_has_nx(void);

/* Enables IA32_EFER.NXE (MSR 0xC0000080 bit 11) when the CPU supports
 * NX. Must run after paging is initialized (PAE paging is required
 * for the NX bit to be honored). Returns 1 when NXE is now active,
 * 0 when the CPU lacks NX support. */
int cpu_enable_nxe(void);

#endif
