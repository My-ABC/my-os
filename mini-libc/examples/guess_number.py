# guess_number.py — mini-libc 猜数字示例（p2l 版，对标 guess_number.c）
#
# 用法：make blibc-game IN=mini-libc/examples/guess_number.py \
#           OUT=build/guess.elf
#
# 注：栈上数组现在也能做 syscall 缓冲——内核 sys_user_buffer_ok
# 对许可范围内的未映射页会走与页错误相同的 demand-map（ring3_
# demand_map_page）。这里仍用模块级 static：零初始化且不依赖
# 栈深，行为与 guess_number.c 的 .bss 缓冲一致。

import t, c
import stdio   # type: ignore  （无 .py/.pyi，extern vararg 声明）
import stdlib  # type: ignore  （stdlib.pyi 提供 atoi/rand/srand 签名）
import time    # type: ignore  （time.pyi 提供 time() 签名）
from stddef import NULL

line: c.Static[t.CArrayN[t.CChar, 64]]


def main() -> t.CInt32:
    number: t.CInt32 = 0
    guess: t.CInt32 = 0
    won: t.CInt32 = 0
    again: t.CInt32 = 1

    while again != 0:
        stdlib.srand(time.time(NULL))
        number = stdlib.rand() % 100 + 1
        won = 0
        while won == 0:
            stdio.printf("Guess the number (1-100): ")
            if stdio.getline(line, 64) < 0:
                stdio.printf("Invalid input. Please enter a number.\n")
                continue
            guess = stdlib.atoi(line)
            if guess < 1 or guess > 100:
                stdio.printf("Please guess a number between 1 and 100.\n")
                continue
            if guess < number:
                stdio.printf("Too low! Try again.\n")
            elif guess > number:
                stdio.printf("Too high! Try again.\n")
            else:
                stdio.printf(
                    "Congratulations! You guessed the number %d!\n",
                    number)
                won = 1

        stdio.printf("Do you want to play again? (y/n): ")
        if stdio.getline(line, 64) < 0 \
                or (line[0] != 'y' and line[0] != 'Y'):
            stdio.printf("Thank you for playing!\n")
            again = 0

    return 0
