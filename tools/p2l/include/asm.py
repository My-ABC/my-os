import t

# p2l 内建汇编指令库（编译器魔法库）。
# parse/expr.py 把 asm.cli()/asm.sti() 直接翻译成 LLVM
# InlineAsm（sideeffect，无操作数），这里的 def 只是
# Pylance/类型检查用的存根，不产生 IR。
# 其余指令（inb/outb/rdtsc/hlt/pause/int3/cpuid 等）暂缓，
# 实现后在此补充对应存根。


def cli() -> t.CVoid: ...
def sti() -> t.CVoid: ...
