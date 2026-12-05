import typing

class TypeBase:
    def __init__(self, name: str):
        self.name = name

    def __or__(self, other: "TypeBase") -> "TypeBase":
        return TypeBase(f"{self.name}{other.name}")
    
    def __getitem__(self, key: typing.Any) -> "TypeBase":
        if self.name == "[N]":
            return TypeBase(f"[{key}]")
        return TypeBase(f"{self.name}[{key}]")


CInt8 = TypeBase("int8_t")
CInt16 = TypeBase("int16_t")
CInt32 = TypeBase("int32_t")
CInt64 = TypeBase("int64_t")

CUInt8 = TypeBase("uint8_t")
CUInt16 = TypeBase("uint16_t")
CUInt32 = TypeBase("uint32_t")
CUInt64 = TypeBase("uint64_t")

CChar = TypeBase("char")
CShort = TypeBase("short")
CInt = TypeBase("int")
CLong = TypeBase("long")
CLongLong = TypeBase("long long")

CUChar = TypeBase("unsigned char")
CUShort = TypeBase("unsigned short")
CUInt = TypeBase("unsigned int")
CULong = TypeBase("unsigned long")
CULongLong = TypeBase("unsigned long long")

CFloat = TypeBase("float")
CDouble = TypeBase("double")

# 顺序根据C语言，比如int8_t(*)[10] 得表示成 
# t.CInt8 | t.CPtr | t.CArrayN[10]，而不是 t.CInt8 | t.CArrayN[10] | t.CPtr
# 支持和上面的用"|", 只能用 t.CInt32 | t.CPtr 表示 int32_t*
CPtr = TypeBase("*")

CArray = TypeBase("[]") # 无限数组，只能在Struct或函数调用使用
# 用例：t.CInt32 | t.CArrayN[N] 表示 int32_t[N] (类型注释)
CArrayN = TypeBase("[N]") # 有限数组, 可以分配到栈上