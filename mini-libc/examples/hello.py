import t, c
import stdio # type: ignore

# hello.c 的 p2l 版本：argc/argv 暂不支持（无 char**/字符串值），
# 只保留问候输出
def main() -> t.CInt32:
    stdio.printf("mini-libc hello from Ring 3 (via p2l)\n")
    return 0
