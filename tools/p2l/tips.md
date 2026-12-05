# p2l 使用提示

## `if` 语句

支持 `if` / `elif` / `else`，条件可以是比较表达式、变量或字面量：

```python
if x > 3:          # Compare -> i1
    ...
elif y:            # int -> icmp != 0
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

原因：IR 里 `alloca` 位于分支基本块内，若让块外代码引用该指针会
违反 SSA dominance，llc 会拒绝。想跨分支使用就把声明提到 `if` 外。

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

### 其它注意点

- `if` 目前只能出现在函数体内，模块级 `if` 报错
- 条件里的 `and`/`or`/`not in` 等 BoolOp 还没实现
