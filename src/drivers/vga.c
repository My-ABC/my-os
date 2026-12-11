#include "stdint.h"
#include "stddef.h"
#include "string.h"
#include "vga.h"
#include "vbe.h"
#include "vt.h"

// VGA 参数
#define VGA_WIDTH 80
#define VGA_HEIGHT 25

/* Hardware-scroll ring: the 32 KiB VGA text window holds 16384
 * cells; we use 200 rows (16000 cells) so the CRTC start address can
 * slide a 25-row window without moving cell data. Only the visible
 * vt uses the ring — inactive vts keep their private 25-row buffer
 * and software scroll. */
#define VT_RING_ROWS       200U
#define VT_RING_CELLS      (VT_RING_ROWS * VGA_WIDTH)
#define VT_RING_MAX_SCROLL (VT_RING_ROWS - VGA_HEIGHT)

#define VGA_MEMORY ((volatile uint16_t*)0xB8000)

/* Per-terminal console state. The active vt renders straight into the
 * physical VGA window; an inactive vt's putchar traffic is redirected
 * to its private cell copy by vt_text_target(), so each terminal keeps
 * its own cursor and colors. */
struct vga_ctx {
    uint16_t cursor_row;
    uint16_t cursor_col;
    uint16_t scroll_row;   /* ring row shown at screen top (active vt) */
    uint8_t current_color;
    uint8_t cursor_enabled;
    /* ANSI CSI(SGR) 状态机：ESC [ <params> m。状态随 vt 保存，
     * 切换终端互不影响。 */
    uint8_t ansi_state;    /* 0=普通 1=收ESC 2=收CSI参数 3=丢弃至序列尾 */
    uint8_t ansi_len;
    uint8_t ansi_buf[24];
    uint8_t ansi_fg;       /* 当前 SGR 前景色（VGA 调色板索引） */
    uint8_t ansi_bg;       /* 当前 SGR 背景色 */
};

static struct vga_ctx vga_ctxs[VT_COUNT];
static volatile uint16_t *vga_target;

/* CRTC cursor start register (index 0x0A), sampled once at init so
 * hide/show can preserve the BIOS default shape via bit5. */
static uint8_t vga_cursor_start;

// ========== 端口 I/O 函数（放在最前面） ==========
static inline void outb(uint16_t port, uint8_t val) {
    __asm__ volatile ("outb %0, %1" : : "a"(val), "Nd"(port));
}

static inline uint8_t inb(uint16_t port) {
    uint8_t val;
    __asm__ volatile ("inb %1, %0" : "=a"(val) : "Nd"(port));
    return val;
}

// ========== 内部函数 ==========
// 内部函数：创建 VGA 条目
static inline uint16_t vga_entry(unsigned char ch, uint8_t color) {
    return (uint16_t)(ch | (color << 8));
}

// 内部函数：获取颜色字节
static inline uint8_t vga_color(enum vga_color fg, enum vga_color bg) {
    return (uint8_t)(fg | (bg << 4));
}

/* 内部函数：更新硬件光标 (仅当该 ctx 属于当前可见终端时写寄存器)。
 * 光标的绝对地址 = (scroll_row + cursor_row) * 80 + col；非活动
 * vt 的 scroll_row 恒为 0，公式退化为普通行地址。 */
static void vga_update_cursor(struct vga_ctx *ctx) {
    uint16_t pos = (uint16_t)((ctx->scroll_row + ctx->cursor_row) *
                              VGA_WIDTH + ctx->cursor_col);

    // 写入光标位置到 VGA 寄存器
    // 0x3D4 是索引寄存器，0x3D5 是数据寄存器
    outb(0x3D4, 0x0F);
    outb(0x3D5, (uint8_t)(pos & 0xFF));
    outb(0x3D4, 0x0E);
    outb(0x3D5, (uint8_t)((pos >> 8) & 0xFF));
}

/* 内部函数：把 CRTC 起始地址指到环形缓冲的 scroll_row 处，使
 * 25 行可见窗口滑过视频内存而不搬运数据。
 * 注意字节序：CRTC 0x0C = start address HIGH，0x0D = LOW
 * （QEMU: params.start_addr = cr[0x0D] | cr[0x0C]<<8，单位=字符
 * 单元格；上次实现把高低字节写反，start=720 实际变成 0xD002，
 * 窗口飞出显存→黑屏）。 */
static void vga_apply_start(struct vga_ctx *ctx) {
    uint16_t start = (uint16_t)(ctx->scroll_row * VGA_WIDTH);
    outb(0x3D4, 0x0C);
    outb(0x3D5, (uint8_t)((start >> 8) & 0xFF));
    outb(0x3D4, 0x0D);
    outb(0x3D5, (uint8_t)(start & 0xFF));
}

/* 内部函数：滚动屏幕。可见 vt 走 CRTC 硬件滚动（起始地址 +1 行，
 * 只在环形缓冲底部回绕时搬一次可见区）；后台 vt 的目标是私有
 * 25 行缓冲，仍用原来的软件滚动。 */
static void vga_scroll(struct vga_ctx *ctx, int vt) {
    volatile uint16_t *target = vga_target;
    if (vt == vt_active_index()) {
        if (ctx->scroll_row == VT_RING_MAX_SCROLL) {
            /* 环形缓冲到底：先把可见 25 行搬回顶部，再正常
             * scroll_row++，否则窗口会越出 200 行环。 */
            uint16_t *dst = (uint16_t *)target;
            uint16_t *src = dst + ctx->scroll_row * VGA_WIDTH;
            for (uint32_t i = 0; i < VGA_WIDTH * VGA_HEIGHT; ++i) {
                dst[i] = src[i];
            }
            ctx->scroll_row = 0;
        }
        ctx->scroll_row++;
        ctx->cursor_row = VGA_HEIGHT - 1;
        ctx->cursor_col = 0;
        /* 新露出的底行是写入前沿，必须清空——否则会显示视频内存
         * 里的陈旧内容（上次会话/回绕前留下的数据）。 */
        uint16_t blank = vga_entry(' ', ctx->current_color);
        uint16_t *frontier = (uint16_t *)target +
            (ctx->scroll_row + VGA_HEIGHT - 1) * VGA_WIDTH;
        for (uint16_t col = 0; col < VGA_WIDTH; ++col) {
            frontier[col] = blank;
        }
        vga_apply_start(ctx);
        return;
    }
    // 将第 1 行到第 24 行上移
    for (uint16_t row = 1; row < VGA_HEIGHT; row++) {
        for (uint16_t col = 0; col < VGA_WIDTH; col++) {
            uint16_t index = row * VGA_WIDTH + col;
            uint16_t prev_index = (row - 1) * VGA_WIDTH + col;
            target[prev_index] = target[index];
        }
    }

    // 清空最后一行
    uint16_t last_row = VGA_HEIGHT - 1;
    for (uint16_t col = 0; col < VGA_WIDTH; col++) {
        uint16_t index = last_row * VGA_WIDTH + col;
        target[index] = vga_entry(' ', ctx->current_color);
    }

    // 光标移到最后一行的开始
    ctx->cursor_row = VGA_HEIGHT - 1;
    ctx->cursor_col = 0;
}

/* 解析当前上下文所属终端的状态与渲染目标。内核态输出固定落在
 * VT_FALLBACK (vt 0)；Ring 3 进程输出落在它自己的 tty。 */
static int vga_select(int *vt_out, struct vga_ctx **ctx_out) {
    int vt = vt_render_index();
    if (vt_out != 0) *vt_out = vt;
    *ctx_out = &vga_ctxs[vt];
    vga_target = (volatile uint16_t *)vt_text_target(vt);
    return vt;
}

// ========== 公共函数 ==========
/* Write the CRTC cursor-shape registers for `ctx` (bit5 of reg 0x0A
 * disables the cursor). Caller must ensure this ctx is the visible vt. */
static void vga_apply_cursor_shape(struct vga_ctx *ctx) {
    outb(0x3D4, 0x0A);
    outb(0x3D5, ctx->cursor_enabled ? vga_cursor_start
                                  : (uint8_t)(vga_cursor_start | 0x20));
}

// 初始化 VGA
void vga_init(void) {
    for (int i = 0; i < VT_COUNT; ++i) {
        vga_ctxs[i].current_color = vga_color(VGA_COLOR_WHITE, VGA_COLOR_BLACK);
        vga_ctxs[i].cursor_row = 0;
        vga_ctxs[i].cursor_col = 0;
        vga_ctxs[i].scroll_row = 0;
        vga_ctxs[i].cursor_enabled = 1;
        vga_ctxs[i].ansi_state = 0;
        vga_ctxs[i].ansi_len = 0;
        vga_ctxs[i].ansi_fg = VGA_COLOR_WHITE;   /* 默认前景=内核文字色 */
        vga_ctxs[i].ansi_bg = VGA_COLOR_BLACK;
    }
    outb(0x3D4, 0x0A);
    vga_cursor_start = inb(0x3D5);
    vga_target = VGA_MEMORY;
    vga_clear();
}

// 清屏
void vga_clear(void) {
    int vt;
    struct vga_ctx *ctx;
    vga_select(&vt, &ctx);
    if (vbe_available()) {
        vbe_clear();
        return;
    }
    if (vt == vt_active_index()) {
        /* 活动 vt：清空整个 200 行环形缓冲并把 CRTC 窗口归零，
         * 避免陈旧行在后续滚动中重新进入视野。 */
        for (uint32_t i = 0; i < VT_RING_CELLS; ++i) {
            vga_target[i] = vga_entry(' ', ctx->current_color);
        }
        ctx->scroll_row = 0;
        vga_apply_start(ctx);
    } else {
        for (uint16_t i = 0; i < VGA_WIDTH * VGA_HEIGHT; i++) {
            vga_target[i] = vga_entry(' ', ctx->current_color);
        }
    }
    ctx->cursor_row = 0;
    ctx->cursor_col = 0;
    if (vt == vt_active_index()) {
        vga_update_cursor(ctx);
    }
}

// 设置颜色
void vga_set_color(enum vga_color fg, enum vga_color bg) {
    struct vga_ctx *ctx;
    vga_select(0, &ctx);
    ctx->current_color = vga_color(fg, bg);
    if (vbe_available()) {
        vbe_set_color((uint8_t)fg, (uint8_t)bg);
    }
}

/* ---- ANSI SGR（ESC [ params m）颜色解析 ----
 * 只支持颜色相关参数：0 重置、30-37/40-47 正常前/背景、
 * 90-97/100-107 亮色前/背景、39/49 恢复默认；其余（加粗等）忽略。
 * ANSI 色序 black,red,green,yellow,blue,magenta,cyan,white 对应
 * VGA 调色板索引见下表（yellow→BROWN，white→LIGHT_GRAY）。 */
static const uint8_t vga_ansi_norm[8] = {
    VGA_COLOR_BLACK, VGA_COLOR_RED, VGA_COLOR_GREEN, VGA_COLOR_BROWN,
    VGA_COLOR_BLUE, VGA_COLOR_MAGENTA, VGA_COLOR_CYAN, VGA_COLOR_LIGHT_GRAY
};
static const uint8_t vga_ansi_bright[8] = {
    VGA_COLOR_DARK_GRAY, VGA_COLOR_LIGHT_RED, VGA_COLOR_LIGHT_GREEN,
    VGA_COLOR_YELLOW, VGA_COLOR_LIGHT_BLUE, VGA_COLOR_LIGHT_MAGENTA,
    VGA_COLOR_LIGHT_CYAN, VGA_COLOR_WHITE
};

static void vga_ansi_apply(struct vga_ctx *ctx) {
    int fg = -1, bg = -1;
    int params[8];
    int n = 0, cur = 0, has = 0;
    for (uint8_t i = 0; i <= ctx->ansi_len; ++i) {
        char c = (char)ctx->ansi_buf[i];
        if (c >= '0' && c <= '9') {
            cur = cur * 10 + (c - '0');
            has = 1;
            continue;
        }
        if (n < 8) params[n++] = has ? cur : 0;
        cur = 0;
        has = 0;
    }
    if (n == 0) params[n++] = 0;
    for (int i = 0; i < n; ++i) {
        int p = params[i];
        if (p == 0) {                       /* 重置 */
            fg = VGA_COLOR_WHITE;
            bg = VGA_COLOR_BLACK;
        } else if (p >= 30 && p <= 37) {
            fg = vga_ansi_norm[p - 30];
        } else if (p >= 40 && p <= 47) {
            bg = vga_ansi_norm[p - 40];
        } else if (p >= 90 && p <= 97) {
            fg = vga_ansi_bright[p - 90];
        } else if (p >= 100 && p <= 107) {
            bg = vga_ansi_bright[p - 100];
        } else if (p == 39) {
            fg = VGA_COLOR_WHITE;
        } else if (p == 49) {
            bg = VGA_COLOR_BLACK;
        }
    }
    if (fg >= 0) ctx->ansi_fg = (uint8_t)fg;
    if (bg >= 0) ctx->ansi_bg = (uint8_t)bg;
    ctx->current_color = vga_color(ctx->ansi_fg, ctx->ansi_bg);
    if (vbe_available()) {
        vbe_set_color(ctx->ansi_fg, ctx->ansi_bg);
    }
}

/* 喂入一个字符；返回 1 表示该字符属于转义序列、不产生字形。 */
static int vga_ansi_feed(struct vga_ctx *ctx, char c) {
    switch (ctx->ansi_state) {
        case 0:
            if ((unsigned char)c == 0x1BU) {
                ctx->ansi_state = 1;
                return 1;
            }
            return 0;
        case 1:
            ctx->ansi_state = 0;
            if (c == '[') {
                ctx->ansi_state = 2;
                ctx->ansi_len = 0;
                return 1;
            }
            return 0;   /* ESC 被吞，c 正常输出 */
        case 2:
            if ((c >= '0' && c <= '9') || c == ';') {
                if (ctx->ansi_len < sizeof(ctx->ansi_buf) - 1) {
                    ctx->ansi_buf[ctx->ansi_len++] = (uint8_t)c;
                } else {
                    ctx->ansi_state = 3;
                }
                return 1;
            }
            if (c == 'm' && ctx->ansi_len < sizeof(ctx->ansi_buf)) {
                ctx->ansi_buf[ctx->ansi_len] = '\0';
                vga_ansi_apply(ctx);
            }
            ctx->ansi_state = 0;
            return 1;   /* 未知序列整体吞掉 */
        case 3:         /* 参数溢出：丢弃至 CSI 最终字节 */
            if (c >= 0x40 && c <= 0x7EU) ctx->ansi_state = 0;
            return 1;
    }
    return 0;
}

// 打印字符
void vga_putchar(char c) {
    int vt;
    struct vga_ctx *ctx;
    vt = vga_select(&vt, &ctx);
    if (vga_ansi_feed(ctx, c)) {
        return;
    }
    if (vbe_available()) {
        vbe_putchar(c);
        return;
    }
    if (c == '\n') {
        // 换行
        ctx->cursor_row++;
        ctx->cursor_col = 0;
    } else if (c == '\r') {
        // 回车
        ctx->cursor_col = 0;
    } else if (c == '\t') {
        // 制表符（4个空格）
        do {
            vga_putchar(' ');
        } while (ctx->cursor_col % 4 != 0);
        return;
    } else if (c == '\b') {
        // 退格
        if (ctx->cursor_col > 0) {
            ctx->cursor_col--;
            uint16_t index = (uint16_t)((ctx->scroll_row + ctx->cursor_row) *
                                        VGA_WIDTH + ctx->cursor_col);
            vga_target[index] = vga_entry(' ', ctx->current_color);
        }
    } else {
        // 普通字符
        uint16_t index = (uint16_t)((ctx->scroll_row + ctx->cursor_row) *
                                    VGA_WIDTH + ctx->cursor_col);
        vga_target[index] = vga_entry((unsigned char)c, ctx->current_color);
        ctx->cursor_col++;
    }

    // 检查是否需要换行
    if (ctx->cursor_col >= VGA_WIDTH) {
        ctx->cursor_row++;
        ctx->cursor_col = 0;
    }

    // 检查是否需要滚动
    if (ctx->cursor_row >= VGA_HEIGHT) {
        vga_scroll(ctx, vt);
    }

    // 更新硬件光标 (仅可见终端)
    if (vt == vt_active_index()) {
        vga_update_cursor(ctx);
    }
}

// 打印字符串
void vga_print(const char* str) {
    for (int i = 0; str[i] != '\0'; i++) {
        vga_putchar(str[i]);
    }
}

// 打印带颜色的字符串
void vga_print_color(const char* str, enum vga_color fg, enum vga_color bg) {
    struct vga_ctx *ctx;
    vga_select(0, &ctx);
    uint8_t old_color = ctx->current_color;
    vga_set_color(fg, bg);
    vga_print(str);
    vga_set_color(old_color & 0x0F, (old_color >> 4) & 0x0F);
}

// 打印信息 (白色)
void vga_print_info(const char* str) {
    vga_print_color("[INFO] ", VGA_COLOR_WHITE, VGA_COLOR_BLACK);
    vga_print_color(str, VGA_COLOR_WHITE, VGA_COLOR_BLACK);
    vga_putchar('\n');
}

// 打印警告 (黄色)
void vga_print_warning(const char* str) {
    vga_print_color("[WARN] ", VGA_COLOR_YELLOW, VGA_COLOR_BLACK);
    vga_print_color(str, VGA_COLOR_WHITE, VGA_COLOR_BLACK);
    vga_putchar('\n');
}

// 打印错误 (红色)
void vga_print_error(const char* str) {
    vga_print_color("[ERROR] ", VGA_COLOR_LIGHT_RED, VGA_COLOR_BLACK);
    vga_print_color(str, VGA_COLOR_WHITE, VGA_COLOR_BLACK);
    vga_putchar('\n');
}

// 打印成功 (绿色)
void vga_print_success(const char* str) {
    vga_print_color("[SUCCESS] ", VGA_COLOR_GREEN, VGA_COLOR_BLACK);
    vga_print_color(str, VGA_COLOR_WHITE, VGA_COLOR_BLACK);
    vga_putchar('\n');
}

// 打印十六进制数
void vga_print_hex(uint32_t num) {
    char hex_chars[] = "0123456789ABCDEF";
    vga_print("0x");
    
    // 从最高位开始打印
    int started = 0;
    for (int i = 28; i >= 0; i -= 4) {
        uint8_t nibble = (num >> i) & 0xF;
        if (nibble != 0 || started || i == 0) {
            vga_putchar(hex_chars[nibble]);
            started = 1;
        }
    }
}

// 打印十进制数
void vga_print_dec(uint32_t num) {
    if (num == 0) {
        vga_putchar('0');
        return;
    }
    
    char buffer[12];
    int i = 0;
    while (num > 0) {
        buffer[i++] = '0' + (num % 10);
        num /= 10;
    }
    
    while (i > 0) {
        vga_putchar(buffer[--i]);
    }
}

// 当前控制台的列数 (VBE 按字符单元格, 文本模式为 80)
uint16_t vga_columns(void) {
    if (vbe_available()) {
        uint32_t columns = vbe_columns();
        if (columns != 0 && columns <= 0xFFFFU) {
            return (uint16_t)columns;
        }
    }
    return VGA_WIDTH;
}

// 当前控制台的行数 (VBE 按字符单元格, 文本模式为 25)
uint16_t vga_rows(void) {
    if (vbe_available()) {
        uint32_t rows = vbe_rows();
        if (rows != 0 && rows <= 0xFFFFU) {
            return (uint16_t)rows;
        }
    }
    return VGA_HEIGHT;
}

// 获取当前光标位置 (VBE 模式下返回字符单元格坐标)
void vga_get_cursor(uint16_t* row, uint16_t* col) {
    struct vga_ctx *ctx;
    vga_select(0, &ctx);
    if (vbe_available()) {
        vbe_get_cursor(row, col);
        return;
    }
    *row = ctx->cursor_row;
    *col = ctx->cursor_col;
}

// 设置光标位置 (VBE 模式下按字符单元格定位)
void vga_set_cursor(uint16_t row, uint16_t col) {
    int vt;
    struct vga_ctx *ctx;
    vt = vga_select(&vt, &ctx);
    if (vbe_available()) {
        vbe_set_cursor(row, col);
        return;
    }
    if (row < VGA_HEIGHT && col < VGA_WIDTH) {
        ctx->cursor_row = row;
        ctx->cursor_col = col;
        if (vt == vt_active_index()) {
            vga_update_cursor(ctx);
        }
    }
}

// 显示/隐藏光标（VBE 模式下转发给帧缓冲光标）
void vga_set_cursor_visible(int visible) {
    int vt;
    struct vga_ctx *ctx;
    vt = vga_select(&vt, &ctx);
    if (vbe_available()) {
        vbe_set_cursor_visible(visible);
        return;
    }
    ctx->cursor_enabled = visible ? 1 : 0;
    if (vt == vt_active_index()) {
        vga_apply_cursor_shape(ctx);
    }
}

/* 供 vt.c 在文本模式终端切换时使用：返回 vt 当前可见窗口顶部
 * 在视频内存环形缓冲中的偏移（单元格数），以及把某 vt 的滚动
 * 状态归零（切换进入时调用，配合整屏 25 行拷贝使用）。 */
uint16_t vga_text_visible_offset(int vt) {
    if (vt < 0 || vt >= VT_COUNT) vt = VT_FALLBACK;
    return (uint16_t)(vga_ctxs[vt].scroll_row * VGA_WIDTH);
}

void vga_text_reset_scroll(int vt) {
    if (vt < 0 || vt >= VT_COUNT) vt = VT_FALLBACK;
    vga_ctxs[vt].scroll_row = 0;
    if (vt == vt_active_index() && !vbe_available()) {
        vga_apply_start(&vga_ctxs[vt]);
    }
}

/* ---- screen snapshot (text mode) ----
 * Layout: [u16 cursor_row][u16 cursor_col][u16 scroll_row]
 *         [u16 cursor_enabled<<8 | current_color]
 *         followed by 80*25 u16 cells of the visible window.
 * Active vt reads the CRTC window inside the video-RAM ring; an
 * inactive vt reads its private 25-row text_cells copy. The color and
 * cursor-enable bits matter because a fullscreen child may have hidden
 * the cursor or changed attributes and never restored them (Ctrl+Z
 * bypasses its SIGINT handler). */

uint32_t vga_screen_save_size(void) {
    return 8U + (uint32_t)VGA_WIDTH * VGA_HEIGHT * sizeof(uint16_t);
}

static uint16_t *vga_screen_cells(int vt, struct vga_ctx *ctx) {
    if (vt == vt_active_index()) {
        return (uint16_t *)VGA_MEMORY + ctx->scroll_row * VGA_WIDTH;
    }
    return vt_text_target(vt);
}

int vga_screen_save(int vt, uint8_t *buf) {
    struct vga_ctx *ctx;
    uint16_t *hdr = (uint16_t *)buf;
    if (vt < 0 || vt >= VT_COUNT || buf == 0 || vbe_available()) {
        return -1;
    }
    ctx = &vga_ctxs[vt];
    hdr[0] = ctx->cursor_row;
    hdr[1] = ctx->cursor_col;
    hdr[2] = ctx->scroll_row;
    hdr[3] = (uint16_t)((uint16_t)ctx->current_color |
                        (ctx->cursor_enabled ? 0x100U : 0U));
    memcpy(buf + 8, vga_screen_cells(vt, ctx),
           (uint32_t)VGA_WIDTH * VGA_HEIGHT * sizeof(uint16_t));
    return 0;
}

int vga_screen_restore(int vt, const uint8_t *buf) {
    struct vga_ctx *ctx;
    const uint16_t *hdr = (const uint16_t *)buf;
    if (vt < 0 || vt >= VT_COUNT || buf == 0 || vbe_available()) {
        return -1;
    }
    ctx = &vga_ctxs[vt];
    /* scroll_row only exists for the active vt's video-RAM ring; an
     * inactive vt renders into the flat 2000-cell text_cells copy, so
     * a nonzero scroll_row there would index past the buffer. */
    ctx->scroll_row = (vt == vt_active_index()) ? hdr[2] : 0;
    ctx->cursor_row = hdr[0];
    ctx->cursor_col = hdr[1];
    if (ctx->scroll_row > VT_RING_MAX_SCROLL) {
        ctx->scroll_row = VT_RING_MAX_SCROLL;
    }
    ctx->current_color = (uint8_t)(hdr[3] & 0xFFU);
    ctx->cursor_enabled = (hdr[3] & 0x100U) ? 1 : 0;
    memcpy(vga_screen_cells(vt, ctx), buf + 8,
           (uint32_t)VGA_WIDTH * VGA_HEIGHT * sizeof(uint16_t));
    if (vt == vt_active_index()) {
        vga_apply_start(ctx);
        vga_apply_cursor_shape(ctx);
        vga_update_cursor(ctx);
    }
    return 0;
}

// 终端切换后由 vt.c 调用：把硬件光标寄存器对准新可见终端的光标。
void vga_console_switched(void) {
    if (vbe_available()) return;
    int active = vt_active_index();
    vga_update_cursor(&vga_ctxs[active]);
    vga_apply_cursor_shape(&vga_ctxs[active]);
}