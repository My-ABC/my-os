/* SPDX-License-Identifier: MIT */
/* snake.c — mini-libc 贪吃蛇示例
 *
 * 在文本控制台上玩贪吃蛇：WASD 移动，吃到食物变长并加分。
 * 渲染用 con_clear + con_cursor_set 直接画到字符网格；
 * 输入用 IO_GETCHAR 非阻塞轮询（无键时返回 0）。
 *
 * 编译：
 *   i686-elf-gcc -m32 -nostdlib -I./mini-libc/include \
 *       mini-libc/examples/snake.c -o build/snake.elf -L./build -lmyc
 */

#include <myos.h>
#include <console.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <sys/syscall.h>

#define W 20
#define H 10
#define MAXLEN (W * H)
#define TICK_US 120000UL   /* 每步 120ms */

static int sx[MAXLEN], sy[MAXLEN];   /* 蛇身，头在 [0] */
static int len;
static int dx = 1, dy = 0;           /* 方向 */
static int fx, fy;                   /* 食物 */
static int score;
static int over;

static int kbhit(void) {
    /* IO_GETCHAR_NB: 非阻塞——无键或非前台返回 0 */
    return (int)syscall0(SYS_IO, IO_GETCHAR_NB);
}

static void place_food(void) {
    int i, x, y, on;
    for (;;) {
        x = rand() % W;
        y = rand() % H;
        on = 0;
        for (i = 0; i < len; ++i)
            if (sx[i] == x && sy[i] == y) { on = 1; break; }
        if (!on) { fx = x; fy = y; return; }
    }
}

/* 差异重绘：每帧先拼进 frame[][]，再与 prev[][] 逐格比较，
 * 只对变化的格子 con_cursor_set + putchar。不再 con_clear 全屏刷新。
 * 网格覆盖 row 0..H+3 / col 0..W+1：上边框 0、下边框 H+1、
 * 计分行 H+2、GAME OVER 行 H+3；游戏区显示在 col 1..W、row 1..H。
 * 墙只是视觉边界，逻辑上仍是穿墙 wrap（nx/ny 取模）。 */
#define GW 48   /* 宽于游戏区，容纳计分/Game Over 文本行 */
#define GH (H + 4)
static char frame[GH][GW];
static char prev[GH][GW];

static void build_frame(void) {
    int i, r, c;
    char b[48];
    memset(frame, ' ', sizeof(frame));
    /* 墙 */
    for (i = 0; i <= W + 1; ++i) {
        frame[0][i] = '-';
        frame[H + 1][i] = '-';
    }
    for (i = 1; i <= H; ++i) {
        frame[i][0] = '|';
        frame[i][W + 1] = '|';
    }
    frame[0][0] = frame[0][W + 1] = '+';
    frame[H + 1][0] = frame[H + 1][W + 1] = '+';
    /* 蛇与食物（显示右移一列） */
    for (i = 0; i < len; ++i)
        frame[sy[i] + 1][sx[i] + 1] = (char)(i == 0 ? '@' : '#');
    frame[fy + 1][fx + 1] = 'o';
    /* 计分行 / 结束行 */
    snprintf(b, sizeof(b), "score=%d  WASD move, Ctrl+C quit", score);
    for (i = 0; b[i] && i < GW; ++i) frame[H + 2][i] = b[i];
    if (over) {
        snprintf(b, sizeof(b), "GAME OVER  final score=%d", score);
        for (i = 0; b[i] && i < GW; ++i) frame[H + 3][i] = b[i];
    }
    /* 与上一帧 diff，只写变化格 */
    for (r = 0; r < GH; ++r)
        for (c = 0; c < GW; ++c)
            if (frame[r][c] != prev[r][c]) {
                con_cursor_set((uint16_t)r, (uint16_t)c);
                putchar(frame[r][c]);
                prev[r][c] = frame[r][c];
            }
}

static void step(void) {
    /* 穿墙：出左边从右边进，出上边从下边进 */
    int nx = (sx[0] + dx + W) % W;
    int ny = (sy[0] + dy + H) % H;
    int eating = (nx == fx && ny == fy);
    /* 不吃时尾节马上让出，撞尾格不算死；吃时整条蛇都算 */
    int lim = eating ? len : len - 1;
    int i;
    for (i = 0; i < lim; ++i)
        if (sx[i] == nx && sy[i] == ny) { over = 1; return; }
    if (eating && len + 1 >= MAXLEN) { over = 1; return; }  /* 满板 = 通关 */
    memmove(&sx[1], &sx[0], (eating ? len : len - 1) * sizeof(int));
    memmove(&sy[1], &sy[0], (eating ? len : len - 1) * sizeof(int));
    sx[0] = nx; sy[0] = ny;
    if (eating) {
        ++len;
        ++score;
        place_food();   /* 此时 sx[] 已含新头，不会把食物刷在蛇身上 */
    }
}

/* Ctrl+C kills the process via SIGINT — restore the cursor first so
 * it does not stay hidden after we are gone. */
static void on_sigint(int sig) {
    (void)sig;
    con_cursor_show();
    _exit(130);
}

/* Ctrl+Z / fg handoff: the shell restores its own screen snapshot
 * while we are backgrounded, so our last-drawn frame no longer
 * matches the display. prev[][] must be invalidated or the diff
 * renderer would skip redrawing walls/food that are actually gone. */
static volatile int need_full_redraw;

static void on_sigcont(int sig) {
    (void)sig;
    need_full_redraw = 1;
    /* The screen snapshot restored the shell's cursor-visible state;
     * games hide it again for the duration of play. */
    con_cursor_hide();
}

int main(void) {
    int c;
    srand((unsigned)time(0));
    signal(SIGINT, on_sigint);
    signal(SIGCONT, on_sigcont);
    con_cursor_hide();
    len = 3;
    sx[0] = W / 2; sy[0] = H / 2;
    sx[1] = sx[0] - 1; sy[1] = sy[0];
    sx[2] = sx[0] - 2; sy[2] = sy[0];

    con_clear();

    place_food();
    memset(prev, 0, sizeof(prev));   /* 强制首帧全量绘制 */
    build_frame();
    while (!over) {
        if (need_full_redraw) {
            need_full_redraw = 0;
            memset(prev, 0, sizeof(prev));
        }
        c = kbhit();
        if (c == 'w' || c == 'W') { if (dy == 0) { dx = 0; dy = -1; } }
        else if (c == 's' || c == 'S') { if (dy == 0) { dx = 0; dy = 1; } }
        else if (c == 'a' || c == 'A') { if (dx == 0) { dx = -1; dy = 0; } }
        else if (c == 'd' || c == 'D') { if (dx == 0) { dx = 1; dy = 0; } }
        step();
        build_frame();
        usleep(TICK_US);
    }
    con_cursor_show();   /* 游戏结束（撞墙/满板）恢复光标 */
    return 0;
}
