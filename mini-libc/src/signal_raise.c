/* SPDX-License-Identifier: MIT */
/* raise() 的 C 桩：'raise' 是 Python 关键字，p2l 无法以此命名函数，
 * signal.py 迁移其余部分，本文件仅保留该符号（无调用者，公开 ABI）。 */
#include <signal.h>
#include <unistd.h>

int raise(int sig) {
    return kill(getpid(), sig);
}
