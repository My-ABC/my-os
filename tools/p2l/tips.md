# p2l 使用提示

## 语法一览

### 模块头

```python
import t, c          # 类型/内建模块（必须）
import stdio         # 库模块：只用于调用时剥离前缀 stdio.printf -> printf
import console       # 同上
```

`import xxx` 不产生任何代码，只登记模块名。

包布局支持：`a/lib.py`、`a/c.py`、`main.py` 同级时——

```python
import a.lib as lib        # lib.quad() typed 调用
import a.c as c            # c.triple()
import a.lib               # 裸点分：绑 'a'，a.lib.quad() / a.c.f() 链式可用
from a.lib import quad     # from 也支持点分路径
from a.c import BASE       # 宏/全局/函数都行
```

裸 `import a.b.c` 绑定顶层 `a`，并把 `a`、`a.b`、`a.b.c` 各前缀
解析注册——`a.f()`（`__init__` 导出）、`a.b.g()`、`a.b.c.h()` 全通，
对应 Python 的包属性链；`b.c.h()` 这类跳级裸名不可用。模块里的
`import sub` / `from . import sub` 会作为子模块再导出，
`a.sub.f()` 同样可用。

模块内部也支持相对导入（`a/lib.py` 里）：

```python
from .c import BASE        # 相对当前文件目录 -> a/c.py
from . import c as cc      # cc.triple() 限定调用
from . import *            # 当前目录所有 .py 模块注册为限定导出
import c                   # 先按自身目录找 a/c.py，再回退根目录
```

`import m` / `import m as x`：若 `m.py`（`a.b` -> `a/b.py`）存在，
其公共名字注册为 **`x.name` 限定导出**——`x.f()` 是 typed 调用、
`x.g` 可读写全局、`x.MACRO` 宏内联、`x.hidden`（@c.Static）报错
"module has no function"；**裸名不绑定**（`import helpers as h`
后 `helpers.add` 报错，只能用 `h.add`）。`m.py` 不存在时（stdio 等）
`m.f()` 照旧剥前缀走 vararg extern。

### 模块导入（from）

```python
from helpers import add, counter   # helpers.py 与本文件同目录
from helpers import *              # 导入全部公共名字
from helpers import add as plus    # as 别名
```

- `from M import ...` 把 `M.py`（`a.b` -> `a/b.py`）的顶层公共名字
  绑定到当前作用域；`M.py` 不存在时按外部模块处理（名字走裸符号，
  调用仍是 vararg 声明）
- **函数** → typed `declare`（跨 .o 链接，带 arity 检查/coerce/kwargs）；
  **全局变量** → `external global`；**`c.Define`** → 宏常量内联；
  **`import m`** → 模块名再导出（`m.f()` 可用）
- 函数**默认导出**（external）；`@c.Static` 装饰器 → internal
  linkage，不可被 import（`from m import static_fn` 报错）；
  `@c.Extern` 显式导出（等同默认）。其它装饰器报错
- 全局变量无 static 概念（Python 语法无法装饰赋值），总是导出
- 限制：扁平命名空间——两个模块导出同名符号会在链接期冲突；
  `from m import f` 与本地 `def f` 同名时时本地定义优先（警告）
- **循环 from-import 报错**并给出链：`circular import: a.py ->
  b.py -> a.py`（菱形导入合法；纯 `import a`/`import b` 互引不
  递归收集，链接期由 ld 解决）
- **`from m import *` 重绑定警告**：不同模块把同一裸名再次导入时
  stderr 输出 `[P2L Warning] 'x' rebound ...`（同模块重复导入、
  以及多个模块再导出同一个 `import t` 这类同一目标，静默）
- **`__init__.py` 包**：`import a` / `from a import x` 先找 `a/__init__.py`
  再找 `a.py`；`__init__` 的顶层公共名字就是包导出。`from a import b`
  中 `b` 不在 `__init__` 导出里时回退为子模块 `a/b.py`（或
  `a/b/__init__.py`），绑定为限定模块名（`b.f()` 可用，裸名不泄漏）。
  `import a.sub as s`、`from a.sub import f` 直接解析 `a/sub.py`

### 存根文件（.pyi，对标 .h）

`.pyi` 是模块的**接口契约**，优先级高于 `.py`：

- **只有 `.pyi`**：它就是该模块的全部导出——相当于 C 的头文件
  （声明产生 typed extern declare，不产生 IR）。
- **`.py` + `.pyi` 共存**：`.pyi` 声明的名字才导出；`.py` 里有而
  `.pyi` 里没有的名字**视同 `@c.Static`**——`from m import x` /
  `m.x` 均报 `has no exported name`。签名/类型以 `.pyi` 为准。
- `.pyi` 可放任意搜索根：与 `.py` 同目录（Python 惯例），或
  `--include` 目录（内核 `include/`，对标 `.h` 位置）。
- **`.pyi+.py` 宏合并**：编译 `.py` 时，同名 `.pyi`（同目录 →
  `--root` 相对模块路径下各搜索根，依次查找）的 `c.Define` 宏自动
  并入本模块命名空间——宏的单一事实源放 `.pyi`，`.py` 不必重复
  定义（`.py` 自身的 `c.Define` 后写覆盖存根值，实现为准）。
  函数/全局不合并：`.py` 是自身定义的唯一权威。
  合并的宏与 `.py` 自带 `c.Define` 一样**只收整型字面量**——
  `X: c.Define = A + 1` 这类表达式/宏引用在 `.py`/`.pyi`/导入
  三处都明确报错（`c.Define requires int constant`），需写字面量；
  但允许一元符号 `X: c.Define = -1`（SIG_ERR 这类负值常用）。
- **`.pyi` 与 `.h` 宏需人工同步**：`.pyi` 是 p2l 消费者看到的契约，
  `.h` 是 C 消费者看到的契约——同一 `#define`/`c.Define` 两处
  必须同值，改一处忘改另一处会造成 p2l/C 行为分歧（无编译期检查）
- **Pylance 看不到合并的宏**：`.py` 函数体里使用同名 `.pyi` 的
  `c.Define` 名字时，编辑器报未定义。惯例是在 `.py` 顶部加
  `if t.TYPE_CHECKING:` 块做注解式声明（`NAME: c.Define`，不带
  值）——Pylance 视 TYPE_CHECKING 为真所以认得，p2l 转译期整体
  跳过不产生 IR，宏值仍由合并提供（见 pit.py/pic.py/ata.py/
  signal.py）
- **Python 关键字不能做函数名**：C 的 `raise()`/`import()` 等
  无法用 `def` 表达（ast.parse 直接失败），需要留 C 桩
  （先例：mini-libc/src/signal_raise.c）

```python
# include/drivers/pit.pyi —— 对标原 pit.h（实现在 src/drivers/pit.py）
import t, c

PIT_FREQUENCY: c.Define = 100
def pit_init(hz: t.CUInt32) -> t.CVoid: ...
def pit_ticks() -> t.CUInt32: ...
```

注意：裸名兜底不受契约限制——`from m import *` 后调用未导出的
`g()` 会落到 vararg extern 声明（同 C 不 include 头文件直接调
extern 函数），能否链接取决于符号是否存在。契约管的是 import
语法能看到什么。

- `.pyi` **不产生 LLVM IR**、不进构建依赖（`build.py`/内核 Makefile
  只编译 `.py`）；`def`/`x: T`/`c.Define`/`import` 语法与 `.py` 完全
  一致，`_collect` 直接复用
- 消费方照常 `from drivers.pit import pit_ticks`（typed declare，
  链接期由 `pit.o` 解析）或 `import drivers.pit` + `pit.pit_ticks()`
- 函数签名即 C 原型：`uint32_t f(void)` -> `def f() -> t.CUInt32`，
  `void` -> `-> t.CVoid`，`char *` 等指针用 `t.CPtr` 系（char* 字符串
  类型尚未实现，见待实现清单）
- `@overload` 定义不导出（类型层多签名，p2l 取最后一个同名 def）
- 限制：vararg C 函数（printf 类）无法用 typed declare 表达，仍走
  `import stdio` 外部模块路径；`if/try` 等语句级内容不收集（存根只
  写顶层声明）

### 构建

```bash
python3 tools/p2l/main.py main.py -o main.ll   # 单文件 -> LLVM IR
python3 tools/p2l/build.py main.py -o app.elf  # 多文件项目 -> ELF
```

`build.py` 从入口文件做**依赖闭包**（import/from/相对/star-import
解析到的本地 `.py` 全部编译），每个模块生成 `.ll`/`.o`（保留目录
结构，默认 `<outdir>/p2l-build/`），最后 `i686-elf-ld` 链接
`libmyc.a`（`--lib`/`--no-libc`/`--workdir` 可调）。外部模块
（stdio、t、c）不产生目标文件。

**宿主机运行**：`build.py`/`make p2l-exe` 链的是 libmyc.a +
MyOS syscall ABI（`int 0x80`，eax=(class<<8)|op）——在宿主机上
该 ABI 落到 Linux ia32 兼容表，IO 全哑（printf 无输出、scanf
返回 -1）。要在宿主机真正跑起来，用真 glibc 链接：

```bash
make p2l IN=test.py OUT=/tmp/t.ll P2L_DEBUG=-g   # 或不加 -g
llc-14 -filetype=obj -o /tmp/t.o /tmp/t.ll        # -g 时走 .s+asmfix
# -g 完整链：llc -filetype=asm -frame-pointer=all → asmfix.py → llvm-mc-14 -triple=i386
gcc -m32 -no-pie /tmp/t.o -o /tmp/t                # 链 glibc
printf '10 5\n' | /tmp/t                           # IO 正常
```

已固化为 `make p2l-host IN=<input.py> [OUT=<out>] [P2L_DEBUG=-g]`
（单文件，不收集依赖；`stdio.printf` 等 extern 直接落到 glibc）。
`-no-pie` 必须：i386 glibc 的 `__libc_start_main` 假设非 PIE 装载。

**调试信息**：`main.py`/`build.py` 加 `-g` 生成 DWARF（v4）——
每个编译单元一个 CU，函数/参数/局部变量/全局变量带 DIE，
逐语句行号表。ELF 里 `gdb` 可直接 `break main`、`info locals`、
`list` 对照源码。列号取语句 `col_offset`（1-based）——
llvm-symbolizer/lldb 可用 `file:line:col`；gdb 的 linespec
不支持列号（gdb 自身限制）。`c.Define` 宏会写入
`.debug_macinfo`（DWARF `-g3` 等价物，含定义行号）——
llvm-dwarfdump/readelf 可查；注意 gdb 对宏信息的支持本身
就很有限（连 gcc `-g3` 的 `.debug_macro` 也查不到）。
v1 限制：行号粒度到**语句**（块内表达式共享该语句位置）；
宏只收本文件 `c.Define`（`.pyi`/from-import 的宏不重复发）；
`.pyi` 存根不产生调试信息；extern 声明无 DWARF。类型名用
p2l 注解原文（`t.CInt8`、`t.CPtr | t.CInt32`，剥离 quals 后
unparse），`ptype`/`info locals` 直接显示 p2l 类型。

**词法块作用域**：`if`/`for`/`while`/`with c.scope()` 的体会
生成 `DILexicalBlock`，块内变量 DIE 挂到最内层块（函数体本身
直接挂 DISubprogram，与 clang 一致）；块内指令的
`DILocation`.scope 同样指向最内层块——llc 按指令位置重建
作用域树，缺了这步块 DIE 不会生成。效果：`with c.scope()`
里声明的同名 `z` 与外层 `z` 在 gdb 里按 PC 正确区分（此前
两个 DIE 都在 subprogram 作用域，gdb 只认一个）。块位置取
块内首条语句。

**参数 DIE**：函数参数的 `DILocalVariable` 带 `arg:` 序号，
llc 落成 `DW_TAG_formal_parameter`——gdb `info args` 只认它，
否则参数混进 `info locals`（实测 `abs_val (v=5)` 帧信息正确）。

**全局变量 DIE**：CU `globals:` 列表只是"声明集"——llc 建立
`llvm::GlobalVariable` ↔ DIE 的关联靠挂在**全局变量本体**上的
`!dbg`（DIGlobalVariableExpression）。缺它时 DIE 无
`DW_AT_location`：external 变量 gdb 还能按符号名兜底，
`c.Static`（internal linkage）变量直接 `<optimized out>`。
`declare.py` 建全局时从 `_scan_globals` 预建的名字映射取 GVE
挂上即可。

**内核调试**：`make build P2L_DEBUG=-g` 让 `src/**/*.py` 带
DWARF 进 `myos.bin`，配 QEMU gdbstub 直接源码级调内核：

```bash
make build P2L_DEBUG=-g
qemu-system-i386 -kernel myos.bin -nographic -serial stdio -s -S &
gdb myos.bin -ex 'target remote :1234' \
    -ex 'break pic.py:16' -ex 'continue' \
    -ex 'info locals' -ex 'list'
```

已实测：`break pic_remap` 停在 def 行（pic.py:11）、`next`
逐语句步进、`mask1/mask2` 读出真实端口值、`list` 对照
`src/drivers/pic.py` 源码。

**prologue 行号**（缺陷 #1 已修）：llc 生成的序言指令没有
`!dbg`，原本 `break func` 落在无行号指令上、`next` 跳出整个
函数。修法分两层——`-g` 时 llc 加 `-frame-pointer=all`（gdb
能识别标准帧序言）；`functiondef` 在 entry 放一条 volatile
哑 store 挂 def 行（`p2l_dbg_marker`，为 asmfix 提供 def 行
.prologue_end 锚点，无参函数没有参数初始化指令就没有 def 行
行表项）；`tools/p2l/asmfix.py` 后处理 `.s`，把每个函数的
`.loc F 0 0`（line-0 无行号标记）改写为其后首个 prologue_end
`.loc` 的行/列。Makefile/build.py 在 `-g` 时走
`llc -filetype=asm → asmfix → llvm-mc -triple=i386` 三步，
非 `-g` 仍是 `-filetype=obj` 直出。

### 声明与宏

```python
x: t.CInt32 = 1                    # 函数内 alloca / 模块级 global
p: t.CInt32 | t.CPtr = c.getadr(x) # 指针（CPtr 可重复：i32**）
VERSION: c.Define = 42             # 整型宏，任何字面量位置可用
x: t.CInt32                        # 纯注解（不初始化）
x: t.CInt32 = expr                 # 重复注解 -> 赋值（同作用域内，
                                   # LLVM 类型必须一致，否则报错）
```

- **模块级变量按源码顺序处理，无前向引用**：`main` 里用到的全局
  必须在 `main` 定义之前声明（`undeclared variable`），与 C 的
  "先声明后使用"一致但比 C 严格——C 允许文件级前向声明，P2L
  没有独立的 extern 声明位置（`.pyi` 里的 extern 变量除外）。
  函数不受此限（`predeclare` 预扫描全部 def）

- 类型：`t.CInt8/16/32/64`、`t.CUInt8/16/32/64`、`t.CChar`、`t.CShort`、
  `t.CInt`、`t.CLong`、`t.CLongLong`、`t.CUChar`、`t.CUShort`、`t.CUInt`、
  `t.CULong`、`t.CULongLong`、`t.CFloat`、`t.CDouble`，`| t.CPtr` 加指针
- **Python 内建别名**（仅类型注解位置）：`int` = `t.CInt32`、
  `float` = `t.CFloat`（i386 下 C int 即 32 位、float 即单精度）；
  可与 `|` 链/`t.CPtr` 组合（`x: int | t.CPtr` = `int*`），
  `c.sizeof(int)`/`c.cast[int](x)` 同样可用；别名只在**注解**里
  生效，表达式里的 `int`/`float` 仍是普通名字
- **`list[T]` / `list[T, N]`**：Python 注解风格的 C 数组别名——
  `list[T]` = `T*`（对标 `t.CArray[T]`）、`list[T, N]` = `T[N]`
  （对标 `t.CArrayN[T, N]`，N 规则相同：整数字面量/`c.Define`/
  常量表达式）；可嵌套（`list[list[t.CInt32, 2], 2]`）、可与
  `| t.CPtr` 组合（`list[T,N] | t.CPtr` = `T(*)[N]`）。
  `list[T,]` 单元素元组按 `list[T]` 处理；裸 `list`（无下标）
  和 `str`/`dict`/`tuple` 不是类型名，报错。
  注意 PEP 585 的 `list` 只收单个类型参数——`list[T, N]`
  是 p2l 扩展，Pylance 可能对双参形式报类型错误（不影响转译）
- `t.CVoid`：仅作返回注解（`-> t.CVoid` 等价于省略）；
  `t.CVoid | t.CPtr` = `void*`（LLVM `i8*`），可继续叠 `CPtr` 得 `void**`
- **裸 `t.CPtr` = `void*`**（`i8*`）；`t.CPtr | t.CPtr` = `void**`
- **`t.CPtr[T]` = 指向 T 的指针**（等价 `T | t.CPtr`）：
  `t.CPtr[t.CInt32]` = `int*`、`t.CPtr[t.CCharPtr]` = `char**`、
  `t.CPtr[t.CPtr[t.CInt32]]` = `int**`、`t.CPtr[t.CVoid]` = `void*`；
  可与 `|` 链组合（`t.CPtr[t.CInt32] | t.CPtr` = `int**`），
  slice 内多基类型报错；字符串注解同样支持
- **`t.CCharPtr` = `char*` 别名**（`i8*`，等价 `t.CChar | t.CPtr`）；
  可继续叠 `| t.CPtr` 得 `char**`
- 指针互转/与整数互转自动 coerce（`bitcast`/`inttoptr`/`ptrtoint`），
  如 `i32*` 赋给 `void*`、`p = 0` 当 NULL
- **字符串注解**（前向引用）：`x: "t.CInt32"`、`def f(p: "t.CInt32")
  -> "t.CVoid"` 均可，内容按类型表达式解析——为 struct 循环引用预留
- **`if t.TYPE_CHECKING:`**（或裸 `TYPE_CHECKING`）：if 体转译期整体
  跳过（类型检查专用代码，里面可以写未定义的 import/名字）；
  `else` 体恒执行。模块级和函数内都支持
- **`t.CArrayN[T, N]` = `T[N]` 数组**（T=元素类型表达式可嵌套，
  N=元素个数：整数字面量/常量表达式/`c.Define` 宏）：
  `t.CArrayN[t.CInt32, 256]`、`t.CArrayN[t.CArrayN[t.CInt32, 2], 3]`
  （二维）、`t.CArrayN[t.CPtr[t.CInt8], 10]`（指针数组）；
  可与 `| t.CPtr` 组合得指针到数组 `t.CPtr[t.CArrayN[t.CInt8, 10]]`
  = `int8_t(*)[10]`。**C 衰变语义**：数组名在表达式中自动转为
  首元素指针——`arr[i]`、`arr + 1`、`f(arr)`、`arr == 0` 全部
  按 `T*` 处理；`&arr` 等价物是 `c.getadr(arr)`（`T(*)[N]`）。
  多维 `arr[i]` 取出的是行指针（再衰变），`arr[i][j]` 正常下标
- **`t.CArray[T]` = `T*`**（对标 C 形参数组 `T a[]` 的 decay；
  无下标变长数组不支持，写 `t.CPtr[T]` 或 `t.CArrayN`）
- **数组初始化**：`[e0, e1, ...]` 用于声明初始化，语义同 C `{...}`
  ——给出的元素按下标落位，**没给的尾部元素补零**（`[7]` 即
  `{7,0,0,...}`，`[1,2,3]` 于 `int[5]` 即 `{1,2,3,0,0}`，
  函数内/模块级一致）；元素须为常量（int/float/字符 `'a'`/NULL/
  嵌套列表/`c.Define`），超出报错；**`[v] * N` 重复填充**（单元素列表乘常量，
  `N` 可为字面量/`c.Define`/常量表达式，`N * [v]` 同效；
  元组 `(v,) * N`、多元素 `[a,b] * N`、负数 N 均报错）与
  **`[..] + [..]` 拼接**可组合（`[9] + [7] * 2 + [6]`）；
  指针元素只接受 NULL/0（字符串/地址
  初始化暂不支持）。仅 AnnAssign 声明处有效，裸赋值 `a = [..]`
  不行
- **数组形参衰变**：`def f(a: t.CArrayN[t.CInt32, 4])` 签名为
  `i32*`（同 `int a[4]` -> `int *a`）；返回数组类型报错
- **指针到数组的元素访问**：`p: t.CPtr[t.CArrayN[T, N]]`
  （`T(*)[N]`）不能 `c.getval(p)[i]`——getval 得到的是数组
  **值**，不可下标。先转元素指针：`e: t.CPtr[T] = p`
  （指针互转 bitcast，C 里对应 `(T*)p`），或利用行衰变
  `mat[i]`（得 `T*`）
- **`t.CFunc[ret, a1, ...]` = 函数指针** `ret(*)(a1, ...)`：
  首元素是返回类型，其余是形参（数组形参衰变为指针、void 形参
  报错）；末尾 `...` 表变参（`t.CFunc[t.CInt32, t.CCharPtr, ...]`）。
  函数名在表达式位即函数指针值（`ir.Function`），可赋给
  `t.CFunc` 变量/形参/返回值、进 `t.CArrayN[t.CFunc[...], N]`
  数组；`fp(args)`/`tab[i](args)`/`get_fp()(args)` 均为间接调用，
  元数检查+实参 coerce 与具名调用一致，变参尾部直传。
  边界：全局/数组常量初始化要求**签名完全一致**（常量不能
  bitcast）；局部赋值/传参/返回走 bitcast，签名不一致静默转
  （同 C 不兼容指针转换的 UB）；`fp == 0`/`fp != NULL` 可用；
  对非函数指针变量 `x()` 报 `x is not a function`（不再落到
  ext_decl 生成幽灵符号）
- **数组全局**：模块级 `t.CArrayN` -> LLVM global `[N x T]`，
  `c.Const` 组合落 `.rodata`；`.pyi` extern 数组声明同样支持
- 模块级初始化必须是常量；**数组名/字符串等变量值不能作模块级
  初始化**（`Q = arr`、`P = "hi"` 均不支持，builder 缺失）——
  改在函数内赋值
- `c.Define` 只能用于模块级整型常量：不能放表达式（宏引用/二元
  运算）、不能在函数内使用或赋值；适合做常量配置（版本号、
  缓冲区大小等）。值允许带一元 `+`/`-` 符号的整数字面量。

### 函数

```python
def main() -> t.CInt32:    # 无参；-> 注解即返回类型，省略 = void
    ...
    return expr            # 可省（自动补 return 0 / void）

def hello() -> t.CVoid:    # t.CVoid 等价于省略返回注解
    ...

def add(a: t.CInt32, b: t.CInt32) -> t.CInt32:   # 位置参数，需类型注解
    return a + b
```

- 参数必须是**位置参数 + 类型注解**（`a: t.CInt32`）；不支持默认值、
  关键字形参、`*args`/`**kwargs`、嵌套函数
- 调用支持**关键字实参** `f(b=2, a=1)`：按形参名归位，可与位置实参
  混用（`f(1, b=2)`）；缺参/未知名/重复赋值报错；无默认值，
  外部函数（printf 等）不支持 kwargs
- 参数在函数内是普通变量：可赋值、可 `c.byref`；与全局同名会触发
  遮蔽警告（函数内指参数，模块级仍指全局）
- 调用按位置传参，实参类型自动 coerce 到形参类型；个数不匹配报错
- 递归调用支持；**函数可先调用后定义**（编译前会按签名预声明，
  前向调用同样做 arity 检查和类型转换）
- **同名 def 重复定义报 `redefinition` 错误**（预扫描阶段即拒绝；
  以后做重载时再放开）

### 语句

| 语句 | 状态 |
|---|---|
| `x: T = e` / `x: T` | ✓ 声明（重复注解=赋值；类型变了报错） |
| `x = e` / `p[i] = e` | ✓ 赋值（目标必须已声明） |
| `if / elif / else` | ✓ 仅函数内，见下文 |
| `with c.scope():` | ✓ 透明块（不产生 IR 块），但有块作用域：体内声明不泄漏到外层 |
| `c.Setlabel("x")` | ✓ 定义标签 x（仅函数内，纯位置标记，无作用域） |
| `with c.Setlabel("x"):` | ✓ 定义标签 x + 块体带作用域（同 `c.scope()`） |
| `raise c.Goto("x")` | ✓ 无条件跳转到标签 x（C `goto` 等价；仅函数内） |
| `return [e]` | ✓ |
| `pass` / `...` | ✓ 空操作 |
| 表达式语句 | 仅 `f(...)` 调用（取副作用） |
| `while cond:` | ✓ 仅函数内；`else` 子句不支持；alloca 提升到入口块 |
| `for i in range(...)` | ✓ 仅函数内；循环变量须先声明；`else` 不支持 |
| `match x: case ...` | ✓ 仅函数内 = C `switch`（见下文） |
| `break` / `continue` | ✓ 循环内和 switch 内（`break` 出最近的循环/switch；`continue` 只作用于循环） |
| `x += 1` 等 AugAssign | ✓ `+= -= *= /= %= <<= >>= //= |= &= ^=`（`//=` 同 `/` 走 sdiv）；**`i++`/`i--` 语法不存在**（Python SyntaxError），用 `i += 1` 或 `c.right_add(i)`/`c.left_add(i)`/`c.right_sub(i)`/`c.left_sub(i)`（见下） |
| `a = b = 1` 多目标、元组解包 | ✗ |
| `assert`、`try`、`del`、`global` | ✗ |

### 表达式

| 形式 | 说明 |
|---|---|
| `1` `3.14` `"str"` `True` `False` | 常量；字符串 → private 全局 `[N x i8]`，用于 printf |
| `'x'` | **字符字面量** → `i32` 常量（C 整型提升，`'a'`=97）；按引号风格区分——`"x"` 仍是字符串指针；`'\t'`/`'\n'`/`'\x41'`/`'\0'` 等转义正常；多字符 `'ab'` 报错（字符串请用双引号） |
| `x` `p[i]` `p[i][j]` | 变量 / 下标（切片、`p[i,j]` 不支持） |
| `+x` `-x` `not x` `~x` | 一元（`~` 仅整数，按 `x ^ -1` lowering） |
| `a+b a-b a*b a/b a%b a<<b a>>b a&b a\|b a^b` | 二元，int/float 分派；**指针算术**：`p+n`/`n+p`/`p-n` 按 pointee 大小 GEP（`p+1` 前进一个元素，等价 `p[1]` 的地址），`p-q` 得元素个数差（ptrdiff，有符号）；`p+=n`/`p-=n` 同理；`p+n` 的 n 会 coerce 到 i32 |
| `a<b a<=b a>b a>=b a==b a!=b` | 比较，支持链式 `1<x<10`；**指针 vs 整型常量 0** 按 `(T*)0` 转换（`p == NULL` 可用，NULL 见 `constant.pyi`）；指针 vs 变量仍报类型错误 |
| `a is b` `a is not b` | 身份比较：指针按地址相等（`p is None`/`p is not None` 即 null 判断）；int/float 无对象身份，退化为 ==/!= |
| `f(args)` `mod.f(args)` `fp(args)` `tab[i](args)` | 调用；`fp` 为 `t.CFunc` 函数指针变量时是**间接调用**（签名取自指针类型，做元数检查+实参 coerce；变参 `...` 尾部直传）；外部函数自动 `declare i32 @f(...)` |
| `fname` / `mod.fname`（表达式位） | **函数名作为值** = 函数指针（`ir.Function` 即 `ret(*)(args)` 值）；可赋给 `t.CFunc` 变量/形参/返回值、放进函数指针数组；变量遮蔽同名函数 |
| `and` `or` | ✓ 短路（and→b if a else False；or→True if a else b），链式左结合 |
| `a if c else b` | ✓ 三元；**分支求值**（两臂只执行一边），phi 汇合；两臂类型按 `_common_ty` 统一，可嵌套 |
| f-string、列表/元组/字典 | ✗ |
| `s.field` Attribute | ✗（struct 不存在） |

### `c.py` 内建

```python
c.byref(x)    # 取地址，仅限函数调用实参位置 -> &x（给 scanf 这类传指针）
c.getadr(x)   # 取地址，任意表达式位置 -> &x（可赋给指针变量、参与运算）
c.getval(p)   # 解引用读 -> *p（只能读；写请用 p[0] = v）
c.cast[T](x)  # 显式转换 -> (T)x；T 用 t.CXxx | t.CPtr 链，
              # 结果符号取目标类型（(uint8_t)x 后比较走无符号）
c.left_add(x)   # ++x：前缀自增，返回新值；x 为任意 lvalue
c.right_add(x)  # x++：后缀自增，返回旧值
c.left_sub(x)   # --x：前缀自减，返回新值
c.right_sub(x)  # x--：后缀自减，返回旧值
c.scope()     # with c.scope(): 透明块
c.sizeof(x)   # sizeof：编译期 i32 常量，x 为类型注解或变量名
c.Define      # 注解型整型宏（仅模块级整型常量）
```

`c.sizeof` 两种实参形态，均编译期求值为 `i32` 常量（不产生指令）：

- **类型注解**：`c.sizeof(t.CInt32)` → 4、`c.sizeof(t.CArrayN[t.CInt32, 4])`
  → 16、`c.sizeof(t.CPtr)` / `c.sizeof(t.CInt32 | t.CPtr)` → 4、
  `c.sizeof(t.CDouble)` → 8；`|` 链与 `t.CPtr[T]`/`t.CArrayN[T,N]` 下标
  均可。`c.sizeof(t.CVoid)` 报错（void 无大小）
- **变量名**：`c.sizeof(arr)` 按声明类型计字节数，**不衰变**
  （`arr: t.CArrayN[t.CInt32,4]` → 16，同 C `sizeof arr`）；
  形参已在签名处衰变为指针，`sizeof(a)` → 4
- 边界报错：`sizeof(x + 1)`/`sizeof(c.getadr(x))`/字面量 →
  「expects a type or a variable name」；未知类型/未知变量名分别报
  「not supported yet」/「unknown name」；不做表达式类型推断、
  不做 int/float/list 别名映射

`++`/`--` 的 lvalue 可以是变量、`p[i]`、`p[0]`（即 `*p`）；
指针按元素 GEP（`char*` 前进 1 字节、`int*` 前进 4），数值/浮点加减。
只要副作用不要返回值时直接 `i += 1` 更简洁。

`byref` 与 `getadr` 的 IR 效果一致，都是取地址；区别只在语法位置
限制——`byref` 专给调用实参用，`getadr` 到处能用。

`c.cast` 覆盖 C 转换语义：int↔int 按目标宽度截断/按**源**符号扩展
（`(uint64_t)(-1)` = 0xFFFF...FFFF）、int↔float（sitofp/fptosi）、
`ptrtoint`/`inttoptr`/指针互转 bitcast。`c.cast[t.CVoid](expr)` 即
`(void)expr`——只保留副作用。裸写 `c.cast(x)` 报错（必须带类型）。

### `asm` 内建（编译器魔法库）

```python
import asm

asm.cli()   # -> call void asm sideeffect "cli", ""()
asm.sti()   # -> call void asm sideeffect "sti", ""()
```

`asm.*` 调用被 parse 层直接翻译成 `ir.InlineAsm`（`sideeffect=True`），
不产生函数调用——对标 C 内联汇编里的 `cli`/`sti` 指令。当前仅
`cli`/`sti` 两个无参指令；`asm.inb`/`asm.rdtsc` 等报
「not implemented yet」，参数个数非 0 报错。存根在
`tools/p2l/include/asm.py`（同 `c.py`/`t.py`，仅供类型检查）。
带参数指令需要 `{ax}`/`{dx}` 固定寄存器约束与 `$N` 操作数语法
（LLVM 14 i386 后端），后续指令按此模式扩展。

### `builtin` 内建（编译器魔法库）

```python
import builtin

def printf_like(fmt: t.CCharPtr, *args) -> t.CInt32:
    # *args 标记 C 变参（...）；形参本身不进签名
    ap: builtin.va_list          # = i8* 变参游标
    builtin.va_start(ap, fmt)    # last 参 i386 忽略，仅对齐 C 语法
    x: int = builtin.va_arg(ap, int)          # 形态一
    y: int = builtin.va_arg[t.CInt32](ap)     # 形态二（等价）
    builtin.va_end(ap)
    return x + y
```

- **变参函数定义**：`def f(a: T, *args)` 生成 `i32 (T, ...)`；
  调用方实参数 >= 固定形参数即可，尾部实参按原类型直传
  （i386 cdecl 全栈传参，`va_arg` 按声明类型读栈槽）
- **`builtin.va_list`** = `i8*` 注解别名；`va_start`/`va_end`
  翻译成 `llvm.va_start`/`llvm.va_end` intrinsic（`&ap` 位转 i8*），
  `va_arg` 手工 load+GEP 推进（int/ptr/float=4B、double/i64=8B），
  `va_copy` 按值拷贝游标。`va_list` 传给辅助函数共享游标
  （同 C `va_list` 数组衰变语义）
- 边界：`va_arg` 类型仅支持 Int/Pointer/Float/Double
  （`void`/数组/struct 报错）；窄整型（i8/i16）报错
  ——C default argument promotion 下 char/short 实参按 int 传，
  必须用 `t.CInt32` 或更宽；`va_start(ap, last)` 的 `last` 必须是
  当前函数最后一个固定形参名（否则报错）；ap/dst 必须是 lvalue
  （`va_arg(get_ap(), T)` 等表达式报错）；`*args` 只是 vararg
  标记，函数体内不能访问 `args`（只能 `va_*` 读变参）；
  `va_end` 不强制配对（同 C 编译器）；`builtin.va_list` 作返回
  类型合法（指向栈参数，C 同样 UB）。存根在
  `tools/p2l/include/builtin.py`

### 类型注解版资格（linkage / volatile）

```python
pub: t.CInt32 = 1                        # 默认 external：可 import/限定访问
priv: c.Static[t.CInt32] = 2             # internal：不导出，import/priv.x 均报错
expl: c.Extern[t.CInt32] = 3             # 显式 external（与默认相同）
ticks: c.Volatile[t.CInt32] = 0          # volatile：每次访存生成 volatile 访存
ticks2: t.CInt32 | c.Volatile = 0        # | 链内裸写法，等价上一行
ticks3: c.Static[c.Volatile | t.CUInt32] = 0  # 资格可叠加/混排
KMAX: c.Const[t.CInt32] = 42        # const：模块级 -> LLVM constant (.rodata)
MASK: t.CInt32 | c.Const = 0xFF     # | 链内裸写法等价
```

- 仅**模块级**变量可用 linkage 资格（`c.Static`/`c.Extern`）；函数内
  alloca 无 linkage 概念，用了报错。`c.Volatile`/`c.Const` 两级皆可
- **`c.Const`**：`c.Const[T]` 或 `T | c.Const`。
  - 模块级全局 → `@x = constant`（进 `.rodata`，nm 显示 `R`）
  - 函数参数/返回注解接受但忽略（C 里顶层 const 本就是 no-op）；
    `c.Volatile` 等其它资格在参数/返回仍报错
  - **局部变量**接受但无 LLVM 效果（alloca 不能是 constant）；
    const 变量（全局/局部/导入）的**二次赋值编译期报错**
    （`x = ..`/`x += ..`/`x++`/`x[i] = ..`/`m.x = ..` 均拦截）
  - `const T *p` 的指针目标 const：LLVM 不透明指针下无差异，
    `c.Const[t.CCharPtr]` 与 `t.CCharPtr` 生成相同 IR
- `c.Static` 全局与 `@c.Static` 函数同规则：`_collect` 不收录，
  `from m import priv` 报 "no exported name"，`m.priv` 报 "no name"
- **`c.Volatile`**：对该变量的每次直接读写生成 `load volatile` /
  `store volatile`（llvmlite 不支持该标志，由生成器在 IR 文本层补）。
  - import 来的 volatile 全局在使用方同样产生 volatile 访存
  - 资格可写成 `c.Volatile[T]`、`T | c.Volatile`、或与其它资格
    嵌套组合；裸 `c.Volatile`（无类型）报错
  - **v1 限制——以下访问形式不携带 volatile**（生成普通访存）：
    - `p: t.CPtr = c.getadr(v); p[0]` / `c.getval(p)`：指针值不带
      类型限定，解引用时 volatile 信息已丢
    - `c.byref(v)` 传给函数后，对方解引用同样不 volatile
    - `v` 是数组元素/结构体成员时的 `v[i]`、`s.field`（待实现）
    - volatile 指针指向的**目标**：`p: c.Volatile[t.CPtr]` 只让
      `p` 本身的读写 volatile，解引用目标的访存不受影响
      （C 里 `T * volatile p` 与 `volatile T *p` 是两个维度，
      p2l v1 只支持前者——"变量本身"volatile）
- 函数的 linkage 仍走装饰器 `@c.Static`/`@c.Extern`（参数/返回
  注解不支持 `c.Static[T]` 包装）

### 库调用

库函数就是普通 `mod.fn(...)` 调用，链接时从 `libmyc.a` 解析：
`stdio.printf/scanf`、`console.con_echo/con_screen_preserve/con_clear/...`、
`stdlib.*` 等。详见 `docs/*/mini-libc/`。

## `if` 语句

支持 `if` / `elif` / `else`，条件可以是比较表达式、变量或字面量：

```python
if x > 3:          # Compare -> i1
    ...
elif y:            # int -> icmp != 0（指针 -> p != null）
    ...
else:
    ...
```

### 分支共享外层变量：可以

两个分支修改同一个外层变量是支持的——赋值沿作用域栈向上查找，
都落到同一个 `alloca`：

```python
x: t.CInt32 = 0
if c:
    x = 1
else:
    x = 2
# x 在这里是 1 或 2
```

### 分支内新声明：不泄漏

`if` 体内用 `x: t.CInt32 = ...` 声明的变量只在该分支作用域内有效
（C 语义），合并点之后引用会报 `undeclared variable`：

```python
if c:
    z: t.CInt32 = 5
# return z   <- 编译错误
```

原因：作用域在编译期弹出，名字直接不可见（alloca 本身已提升到
函数入口块，不存在 dominance 问题）。想跨分支使用就把声明提到
`if` 外。

### 分支内重新注解同名变量：遮蔽（shadowing）+ 警告

分支里对**外层已声明**的名字再写 `x: t.CInt32 = ...`，会在分支
作用域新建独立 `alloca`，不影响外层变量；编译器会向 **stderr**
输出警告（不阻止编译）：

```
[P2L Warning] Line 8: Variable 'x' shadows an outer variable.
Use bare assignment 'x = ...' to modify the outer one.
```

```python
x: t.CInt32 = 10
if 1:
    x: t.CInt32 = 99   # 警告 + 新 alloca x.1，只在分支内可见
    printf("inner: %d", x)   # 99
printf("outer: %d", x)       # 10
```

想修改外层变量用裸赋值 `x = 99`（无注解），不会触发警告。
函数内声明遮蔽模块级全局变量同样会警告。

### 分支里可以 `return`

```python
if x > 0:
    return 1
else:
    return 0
```

分支以 `return` 等终止指令结束时不会再补跳转汇合块；两个分支
都 return 时整个 `if` 不产生 `end` 块，IR 依然合法。`elif` 链
里混用 return 同样可以。

### 有符号 / 无符号

`t.CUInt*`/`t.CUChar`/`t.CUShort`/`t.CUInt`/`t.CULong`/`t.CULongLong`
（即 `CU` 前缀）按无符号处理：

- 比较 → `icmp unsigned`（`u > 3000000000` 对 `CUInt32` 成立）
- `/`、`%` → `udiv`/`urem`；`>>` → `lshr`
- 拓宽转换 → `zext`（`CUInt8` 200 → `CInt32` 得 200 而非 -56）
- 混合表达式任一侧无符号则结果按无符号（除移位取左操作数符号）
- 函数返回值符号跟随 `-> t.CUInt32` 注解；库函数（printf 等）按有符号

### 其它注意点

- `if`/`while` 目前只能出现在函数体内，模块级报错
- 条件里的 `not in`/`is not in` 等 BoolOp 组合还没实现
- `return`/`break`/`continue`（以及双分支都终止的 `if`）之后，同块
  的后续语句一律判定为死代码直接跳过——保证 IR 中终止指令之后
  不再出现其它指令

## `while` 语句

支持 `while cond:`（仅函数内），`break`/`continue` 可用且作用于最内层循环：

```python
i: t.CInt32 = 0
while i < 10:
    i = i + 1
    if i == 4:
        continue        # 跳到下一轮条件判断
    if i > 8:
        break           # 跳出循环
```

- `while ... else:` 不支持（报 `while ... else not supported yet`）
- 循环内声明的变量作用域规则与 `if` 相同：只在循环体内有效。变量
  的内存位置（alloca）在函数入口一次性分配；但**带初始化表达式时，
  赋值语句留在循环体里、每轮都会执行**——是"进入块初始化"语义，
  不是自动保留上一轮的值
- 循环体以 `break`/`return` 等终止时不再补回边；`break`/`continue`
  之后同块的语句是死代码，会被跳过（不会在终止指令后追加指令）
- 条件每轮重新求值；`while 0:` 一类永假条件不产生循环体代码路径

## `for` 语句

支持 `for i in range(...)`（仅函数内），循环变量**必须先声明**：

```python
i: t.CInt32
for i in range(10):          # 0..9
for i in range(2, 10):       # 2..9
for i in range(0, 10, 2):    # 0,2,4,6,8
for i in range(9, 0, -1):    # 9..1（负 step 自动反向）
```

- `range` 三个实参各只求值一次；step 正负运行时判断（`select` 选
  `<`/`>` 比较）
- `continue` 先执行 `i += step` 再判条件（C `for` 语义）；`break`
  直接退出
- 只支持 `range()` 迭代；`for x in 列表`、元组目标、`for ... else`
  均报错
- 循环变量是外层已声明变量：循环结束后保留最后值（C 语义）
- 嵌套 `for` 复用外层循环变量名会打 `[P2L Warning]`——内层会
  覆盖外层计数器（C/Python 同名绑定语义，通常是笔误）

### `with c.For(cond, incr)`：C `for` 的 cond/incr 段

`for x in range()` 覆盖不了任意条件/步进的 C `for` 时，用
`with c.For`——init 写在 `with` 前的普通赋值，cond/incr 是表达式：

```python
i: t.CInt32 = 0
s: t.CInt32 = 0
with c.For(i < 5, c.right_add(i)):   # = for (; i < 5; i++)
    s += i
# for (; i < n; i += 2) 写成 incr=c.left_add 不行（那是 ++i）；
# 任意副作用表达式都可：c.For(k < 8, step(c.getadr(k)))
```

- incr 惯用 `c.right_add(i)`/`c.left_add(i)`（`i++`/`++i`，返回值
  丢弃）；也可是任意表达式（函数调用等副作用）
- `continue` 先跑 incr 再判 cond（同 C for）；`break` 直接退出。
  注意与 `for x in range()` 的 `continue`（跳下一元素）路径不同
  但各自正确——从 Python for 迁移时别混淆
- init 必须写在 `with` 前的普通赋值：`with` item 在 Python AST 里
  只能是表达式、不能是赋值语句，这是语法限制而非设计选择
  （C99 `for (int i = 0; ...)` 的等价形态 = 外面声明 + `with` 体）
- cond 可为常量：`with c.For(1, c.right_add(n))` + `break` 即
  C `for (;;)` 形态
- 嵌套/混合：`gen.loops`/`gen.breaks` 是栈，`continue`/`break`
  只作用于最内层循环——`while` 里套 `c.For` 时 `continue` 跳
  c.For 的 incr（不是 while 的 cond），与 C 一致
- 仅函数内、恰好 2 个位置实参、不支持 `as` 目标/关键字实参

## `match` 语句（= C `switch`）

借 Python `match`/`case` 语法实现 C switch，仅函数内，主题必须是
整数类型：

```python
match scancode:
    case 0x01:                      # 单值
        handled = 1
    case 0x3A | 0x3B:               # or-pattern：多值共享一个体
        shift = 1
        break
    case -1:                        # 负值常量
        handled = 2
    case _:                         # default（位置即 C default 位置）
        handled = 0
```

- **C 语义**：body 未遇 `break`/`return` 时向**源码序的下一个
  label** fallthrough（含 default——`default:` 在 C 里只是一个
  label，位置参与 fallthrough 链）；`break` 跳出整个 switch
- 派发用 LLVM `switch` 指令（可降级为跳转表）；重复 case 值报错
- `case _` 与 `case x`（捕获名）都作 default；多个 default 报错；
  `case P as name` 按 P 匹配、忽略绑定名
- **不支持**：guard（`case x if cond:`）、字符串/类/序列等非整型
  pattern、`match` 在模块级
- `break`/`continue` 作用域：switch 内 `break` 出 switch；switch
  嵌在循环里时 `continue` 仍作用于外层循环（C 语义）

## `goto` / 标签

C `goto` 等价物：标签 + `raise c.Goto("name")` 无条件跳转，仅函数内。
标签有两种定义形态：

```python
def f() -> t.CInt32:
    i: t.CInt32 = 0
    c.Setlabel("top")              # 裸语句：纯位置标记，无作用域
    i = i + 1
    if i < 10:
        raise c.Goto("top")        # 后向跳转（循环）
    with c.Setlabel("done"):       # with 形态：块体带作用域
        i = i + 100
    return i
```

- **预扫描**：函数体编译前先收集全部 `c.Setlabel`，`raise c.Goto`
  可前向引用后面才定义的标签；**未定义标签 / 重名标签编译期报错**
- `with c.Setlabel("x"):` 的块体与 `with c.scope():` 一样有词法
  作用域（体内声明不泄漏）；裸 `c.Setlabel("x")` 无作用域
- 标签是**函数作用域**（同 C）：goto 可跨 if/while/with 边界跳转，
  也可跳进块内；跳过的声明对应 alloca 已提升到入口块、值未初始化
  （同 C 跳过初始化）
- 死代码豁免：goto/return/break 后的 `c.Setlabel` 仍会落块
  （它是潜在跳转目标）；`if TYPE_CHECKING:` 等编译期死分支里的
  标签块自动补 `unreachable`
- 其它 `raise` 形式、模块级 label/goto 均报错
