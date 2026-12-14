#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <stdbool.h>

int main() {
    static char line[64]; /* .bss: keeps the buffer off the demand-mapped
                           * stack (zero-init, no dependence on stack depth;
                           * syscall buffers on permitted-but-unmapped stack
                           * pages are demand-mapped by the kernel anyway) */
    while (true) { // 初始化游戏循环
        srand(time(NULL)); // 设置种子为当前时间
        int number = rand() % 100 + 1; // 生成随机数（1-100）
        while (true) { // 猜数字循环
            printf("Guess the number (1-100): ");
            if (getline(line, sizeof(line)) < 0) {
                printf("Invalid input. Please enter a number.\n");
                continue;
            }
            int guess = atoi(line);
            if (guess < 1 || guess > 100) {
                printf("Please guess a number between 1 and 100.\n");
                continue;
            }
            if (guess < number) {
                printf("Too low! Try again.\n");
            } else if (guess > number) {
                printf("Too high! Try again.\n");
            } else {
                printf("Congratulations! You guessed the number %d!\n", number);
                break; // Start a new game
            }
        }

        printf("Do you want to play again? (y/n): ");
        if (getline(line, sizeof(line)) < 0 ||
            (line[0] != 'y' && line[0] != 'Y')) {
            printf("Thank you for playing!\n");
            break;
        }
    }
    return 0;
}
