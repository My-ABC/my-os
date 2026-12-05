from contextlib import contextmanager
import sys

class Writer:
    def __init__(self,f=None, *, tab_size=4, indent_char=' '):
        self._out = []
        self._indent = 0
        self._tab = tab_size
        self._tc = indent_char
        self._len = 0
        self.f = f

        self._dirty = False
        self._cache = ""

    def clear(self):
        self._out = []
        self._indent = 0
        self._len = 0
        self._dirty = False
        self._cache = ""
        return self

    reset = clear

    def write(self, s):
        if s == '':
            return self
        elif s == '\n':
            self._out.append('\n')
            self._len += 1
            self._dirty = True
            return self
        # 逐行处理：每个非空行都带当前缩进；空行（连续/行尾换行）不留空白
        indent = (self._tc * self._tab) * self._indent
        for i, line in enumerate(s.split('\n')):
            if i:
                self._out.append('\n')
                self._len += 1
            if line:
                out = indent + line
                self._out.append(out)
                self._len += len(out)

        self._dirty = True

        return self

    def writeln(self, s=''):
        return self.write(s + '\n')

    def print(self, *string, sep=' ', end='\n'):
        self.write(sep.join(str(s) for s in string) + end)
        return self

    def writef(self, fmt, *args):
        return self.writeln(fmt.format(*args))
    
    def save(self, f=None):
        # _dirty 只表示 get 缓存过期；是否有内容要看 _out 本身，
        # 否则 get() 之后 save() 会因 _dirty=False 而漏写。
        if not self._out:
            return self
        c = ''.join(self._out)
        target = f if f is not None else self.f
        
        if target is None or target is sys.stdout:
            sys.stdout.write(c)
        elif target is sys.stderr:
            sys.stderr.write(c)
        elif isinstance(target, str):
            with open(target, 'w', encoding='utf-8') as fp:
                fp.write(c)
        elif hasattr(target, 'write') and hasattr(target, 'close'):
            target.write(c)
        else:
            raise ValueError(f"Unsupported file type: {type(target)}")

        # 已落盘的内容从缓冲区移除，避免之后 write()+get 重复输出
        self._out = []
        self._len = 0
        self._dirty = False
        self._cache = ""
        return self

    def flush(self,f=None):
        self.save(f)
        self.clear()
        return self

    def incind(self):
        self._indent += 1
        return self

    def decind(self):
        self._indent -= 1
        if self._indent < 0:
            raise ValueError("Indent level cannot be negative")
        return self

    @contextmanager
    def indent(self):
        try:
            self.incind()
            yield
        finally:
            self.decind()

    @property
    def get(self):
        if self._dirty:
            self._cache = ''.join(self._out)
            self._dirty = False
        return self._cache
    
    out = get
    output = get

    def __str__(self):
        return self.get

    def __len__(self):
        return self._len

    def __bool__(self):
        return bool(self._out)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        # 只关真正打开的文件；sys.stdout/stderr 是共享流，不能关
        if (self.f is not None and self.f not in (sys.stdout, sys.stderr)
                and hasattr(self.f, 'close')):
            self.f.close()