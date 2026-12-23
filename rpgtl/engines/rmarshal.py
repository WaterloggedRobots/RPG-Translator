"""Ruby Marshal 4.8 reader and writer.

RPG Maker XP, VX and VX Ace store their data (``*.rxdata``, ``*.rvdata``,
``*.rvdata2``) as Ruby objects dumped with ``Marshal.dump``. This module loads
such a stream into plain Python objects, lets the caller edit them, and dumps
them back so that Ruby (and the game) loads the result unchanged apart from the
edits.

Mapping:

* ``nil``/``true``/``false``/Fixnum/Bignum -> ``None``/``bool``/``int``
* Float -> ``float``
* Symbol -> :class:`Symbol`
* String -> :class:`RString` (raw bytes plus instance variables such as ``E``)
* Array -> ``list``; Hash -> :class:`RHash`
* Object -> :class:`RObject`; ``_dump`` user types such as ``Table``, ``Color``
  and ``Tone`` -> :class:`RUserDef` (raw bytes kept as they are)

Shared references (``@`` links) are kept: an object that appears twice in the
input is the same Python object, and it is written once followed by links.
"""

from __future__ import annotations

import io
import struct

__all__ = [
    "Symbol", "RString", "RHash", "RObject", "RUserDef", "RUserMarshal",
    "RStruct", "RRegexp", "RExtended", "RUClass", "RClassRef", "RIvarWrap",
    "RData", "loads", "dumps", "load", "dump", "MarshalError",
]


class MarshalError(ValueError):
    pass


class Symbol(str):
    """A Ruby symbol. Compares equal to its name as a plain ``str``."""

    __slots__ = ()

    def __repr__(self) -> str:
        return f":{str.__str__(self)}"


class RString:
    """A Ruby String: raw bytes plus instance variables (encoding flags)."""

    __slots__ = ("data", "ivars")

    def __init__(self, data: bytes = b"", ivars: dict | None = None):
        self.data = bytes(data)
        self.ivars = ivars if ivars is not None else {}

    @property
    def encoding(self) -> str:
        if "E" in self.ivars:
            return "utf-8" if self.ivars["E"] is True else "ascii"
        enc = self.ivars.get("encoding")
        if isinstance(enc, RString):
            return enc.data.decode("ascii", "replace")
        # RGSS1/2 strings carry no encoding but are UTF-8 in practice.
        return "utf-8"

    @property
    def text(self) -> str:
        enc = self.encoding
        if enc == "ascii":
            enc = "utf-8"
        try:
            return self.data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            try:
                return self.data.decode("utf-8")
            except UnicodeDecodeError:
                return self.data.decode("cp932", "replace")

    @text.setter
    def text(self, value: str) -> None:
        self.data = value.encode("utf-8")
        if self.ivars.get("E") is False:
            # A binary/ASCII string now holds UTF-8: mark it as UTF-8.
            self.ivars["E"] = True

    def copy_with(self, value: str) -> "RString":
        s = RString(b"", dict(self.ivars))
        s.text = value
        return s

    def __repr__(self) -> str:
        return f"RString({self.text!r})"


class RHash:
    """A Ruby Hash, kept as an ordered list of ``(key, value)`` pairs."""

    __slots__ = ("pairs", "default", "has_default")

    def __init__(self, pairs=None, default=None, has_default=False):
        self.pairs = pairs if pairs is not None else []
        self.default = default
        self.has_default = has_default

    def values(self):
        return [v for _, v in self.pairs]

    def get(self, key, fallback=None):
        for k, v in self.pairs:
            if _key_eq(k, key):
                return v
        return fallback

    def __repr__(self) -> str:
        return f"RHash({self.pairs!r})"


def _key_eq(a, b) -> bool:
    if isinstance(a, RString):
        a = a.text
    if isinstance(b, RString):
        b = b.text
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    return a == b


class RObject:
    """A plain Ruby object: class name plus instance variables (``@name``)."""

    __slots__ = ("cls", "ivars")

    def __init__(self, cls: str, ivars: dict | None = None):
        self.cls = cls
        self.ivars = ivars if ivars is not None else {}

    def get(self, name: str, fallback=None):
        return self.ivars.get(name if name.startswith("@") else "@" + name, fallback)

    def set(self, name: str, value) -> None:
        self.ivars[name if name.startswith("@") else "@" + name] = value

    def __repr__(self) -> str:
        return f"RObject({self.cls}, {list(self.ivars)})"


class RUserDef:
    """An object dumped with ``_dump`` (``Table``, ``Color``, ``Tone``...)."""

    __slots__ = ("cls", "data", "ivars")

    def __init__(self, cls: str, data: bytes, ivars: dict | None = None):
        self.cls = cls
        self.data = data
        self.ivars = ivars if ivars is not None else {}

    def __repr__(self) -> str:
        return f"RUserDef({self.cls}, {len(self.data)} bytes)"


class RUserMarshal:
    """An object dumped with ``marshal_dump``."""

    __slots__ = ("cls", "obj")

    def __init__(self, cls: str, obj=None):
        self.cls = cls
        self.obj = obj


class RStruct:
    __slots__ = ("cls", "members")

    def __init__(self, cls: str, members=None):
        self.cls = cls
        self.members = members if members is not None else []


class RRegexp:
    __slots__ = ("source", "options", "ivars")

    def __init__(self, source: bytes, options: int, ivars: dict | None = None):
        self.source = source
        self.options = options
        self.ivars = ivars if ivars is not None else {}


class RExtended:
    """An object extended with a module (``e`` record)."""

    __slots__ = ("module", "obj")

    def __init__(self, module: str, obj=None):
        self.module = module
        self.obj = obj


class RUClass:
    """A built-in type subclass instance (``C`` record)."""

    __slots__ = ("cls", "obj")

    def __init__(self, cls: str, obj=None):
        self.cls = cls
        self.obj = obj


class RClassRef:
    __slots__ = ("kind", "name")  # kind: 'c', 'm' or 'M'

    def __init__(self, kind: str, name: bytes):
        self.kind = kind
        self.name = name


class RIvarWrap:
    """Instance variables attached to a value that has no ``ivars`` slot."""

    __slots__ = ("obj", "ivars")

    def __init__(self, obj, ivars: dict):
        self.obj = obj
        self.ivars = ivars


class RData:
    __slots__ = ("cls", "obj")

    def __init__(self, cls: str, obj=None):
        self.cls = cls
        self.obj = obj


# --------------------------------------------------------------------------
# Reader


class _Reader:
    def __init__(self, data: bytes):
        self.buf = data
        self.pos = 0
        self.symbols: list[Symbol] = []
        self.objects: list = []

    def byte(self) -> int:
        if self.pos >= len(self.buf):
            raise MarshalError("unexpected end of data")
        b = self.buf[self.pos]
        self.pos += 1
        return b

    def raw(self, n: int) -> bytes:
        if n < 0 or self.pos + n > len(self.buf):
            raise MarshalError("unexpected end of data")
        b = self.buf[self.pos:self.pos + n]
        self.pos += n
        return b

    def long(self) -> int:
        c = self.byte()
        if c >= 128:
            c -= 256
        if c == 0:
            return 0
        if 5 <= c <= 127:
            return c - 5
        if -128 <= c <= -5:
            return c + 5
        if c > 0:
            x = 0
            for i in range(c):
                x |= self.byte() << (8 * i)
            return x
        n = -c
        x = -1
        for i in range(n):
            x &= ~(0xFF << (8 * i))
            x |= self.byte() << (8 * i)
        return x

    def bytes_(self) -> bytes:
        return self.raw(self.long())

    def symbol(self) -> Symbol:
        t = self.byte()
        if t == ord(":"):
            return self._new_symbol()
        if t == ord(";"):
            return self.symbols[self.long()]
        if t == ord("I"):
            # Symbol with encoding ivars (non-ASCII symbol names).
            sym = self.symbol()
            for _ in range(self.long()):
                self.symbol()
                self.value()
            return sym
        raise MarshalError(f"expected symbol, got {chr(t)!r} at {self.pos - 1}")

    def _new_symbol(self) -> Symbol:
        name = self.bytes_().decode("utf-8", "surrogateescape")
        sym = Symbol(name)
        self.symbols.append(sym)
        return sym

    def _register(self, obj) -> int:
        self.objects.append(obj)
        return len(self.objects) - 1

    def ivar_pairs(self) -> dict:
        out = {}
        for _ in range(self.long()):
            k = self.symbol()
            out[str(k)] = self.value()
        return out

    def value(self):
        t = chr(self.byte())
        if t == "0":
            return None
        if t == "T":
            return True
        if t == "F":
            return False
        if t == "i":
            return self.long()
        if t == ":":
            return self._new_symbol()
        if t == ";":
            return self.symbols[self.long()]
        if t == "@":
            idx = self.long()
            try:
                return self.objects[idx]
            except IndexError:
                raise MarshalError(f"bad object link {idx}") from None
        if t == '"':
            s = RString(self.bytes_())
            self._register(s)
            return s
        if t == "I":
            idx = len(self.objects)
            inner = self.value()
            ivars = self.ivar_pairs()
            if isinstance(inner, (RString, RRegexp, RUserDef)):
                inner.ivars.update(ivars)
                return inner
            wrap = RIvarWrap(inner, ivars)
            if idx < len(self.objects) and self.objects[idx] is inner:
                self.objects[idx] = wrap
            return wrap
        if t == "[":
            arr: list = []
            self._register(arr)
            for _ in range(self.long()):
                arr.append(self.value())
            return arr
        if t in "{}":
            h = RHash()
            self._register(h)
            for _ in range(self.long()):
                k = self.value()
                h.pairs.append((k, self.value()))
            if t == "}":
                h.default = self.value()
                h.has_default = True
            return h
        if t == "o":
            o = RObject(str(self.symbol()))
            self._register(o)
            o.ivars = self.ivar_pairs()
            return o
        if t == "u":
            cls = str(self.symbol())
            u = RUserDef(cls, self.bytes_())
            self._register(u)
            return u
        if t == "U":
            u = RUserMarshal(str(self.symbol()))
            self._register(u)
            u.obj = self.value()
            return u
        if t == "f":
            raw = self.bytes_()
            txt = raw.split(b"\0", 1)[0].decode("ascii")
            if txt == "nan":
                f = float("nan")
            elif txt == "inf":
                f = float("inf")
            elif txt == "-inf":
                f = float("-inf")
            else:
                f = float(txt)
            f = _Float(f)
            f.raw = raw
            self._register(f)
            return f
        if t == "l":
            sign = chr(self.byte())
            n = self.long()
            data = self.raw(n * 2)
            v = int.from_bytes(data, "little")
            if sign == "-":
                v = -v
            self._register(v)
            return v
        if t == "S":
            s = RStruct(str(self.symbol()))
            self._register(s)
            for _ in range(self.long()):
                k = self.symbol()
                s.members.append((k, self.value()))
            return s
        if t == "/":
            src = self.bytes_()
            r = RRegexp(src, self.byte())
            self._register(r)
            return r
        if t == "e":
            mod = str(self.symbol())
            e = RExtended(mod)
            idx = len(self.objects)
            e.obj = self.value()
            if idx < len(self.objects) and self.objects[idx] is e.obj:
                self.objects[idx] = e
            return e
        if t == "C":
            cls = str(self.symbol())
            c = RUClass(cls)
            idx = len(self.objects)
            c.obj = self.value()
            if idx < len(self.objects) and self.objects[idx] is c.obj:
                self.objects[idx] = c
            return c
        if t in "cmM":
            ref = RClassRef(t, self.bytes_())
            self._register(ref)
            return ref
        if t == "d":
            d = RData(str(self.symbol()))
            self._register(d)
            d.obj = self.value()
            return d
        raise MarshalError(f"unsupported marshal type {t!r} at {self.pos - 1}")


class _Float(float):
    """A float that keeps its identity (for ``@`` links) and its original text."""

    raw: bytes = b""


def loads(data: bytes):
    """Load the first Marshal object in ``data``."""
    obj, _ = loads_with_end(data)
    return obj


def loads_with_end(data: bytes, pos: int = 0):
    if data[pos:pos + 2] != b"\x04\x08":
        raise MarshalError("not a Ruby Marshal 4.8 stream")
    r = _Reader(data)
    r.pos = pos + 2
    obj = r.value()
    return obj, r.pos


def load(fp):
    return loads(fp.read())


# --------------------------------------------------------------------------
# Writer


class _Writer:
    def __init__(self):
        self.out = io.BytesIO()
        self.symbols: dict[str, int] = {}
        self.objects: dict[int, int] = {}
        self.count = 0
        self._keep: list = []  # keeps ids stable while dumping

    def w(self, b: bytes) -> None:
        self.out.write(b)

    def byte(self, c: str | int) -> None:
        self.out.write(bytes([ord(c) if isinstance(c, str) else c]))

    def long(self, x: int) -> None:
        if x == 0:
            self.w(b"\x00")
        elif 0 < x < 123:
            self.w(bytes([x + 5]))
        elif -124 < x < 0:
            self.w(struct.pack("b", x - 5))
        else:
            buf = bytearray()
            v = x
            for _ in range(4):
                buf.append(v & 0xFF)
                v >>= 8
                if (x >= 0 and v == 0) or (x < 0 and v == -1):
                    break
            n = len(buf)
            self.w(struct.pack("b", n if x >= 0 else -n))
            self.w(bytes(buf))

    def bytes_(self, b: bytes) -> None:
        self.long(len(b))
        self.w(b)

    def symbol(self, name: str) -> None:
        name = str(name)
        idx = self.symbols.get(name)
        if idx is not None:
            self.byte(";")
            self.long(idx)
            return
        self.symbols[name] = len(self.symbols)
        raw = name.encode("utf-8", "surrogateescape")
        try:
            raw.decode("ascii")
        except UnicodeDecodeError:
            # Non-ASCII symbol names carry an encoding flag.
            self.byte("I")
            self.byte(":")
            self.bytes_(raw)
            self.long(1)
            self.symbol("E")
            self.byte("T")
            return
        self.byte(":")
        self.bytes_(raw)

    def _link(self, obj) -> bool:
        idx = self.objects.get(id(obj))
        if idx is not None:
            self.byte("@")
            self.long(idx)
            return True
        return False

    def _remember(self, obj) -> None:
        self._keep.append(obj)
        self.objects[id(obj)] = self.count
        self.count += 1

    def ivars(self, ivars: dict) -> None:
        self.long(len(ivars))
        for k, v in ivars.items():
            self.symbol(k)
            self.value(v)

    def value(self, obj) -> None:
        if obj is None:
            self.byte("0")
        elif obj is True:
            self.byte("T")
        elif obj is False:
            self.byte("F")
        elif isinstance(obj, Symbol):
            self.symbol(obj)
        elif isinstance(obj, int) and not isinstance(obj, bool):
            if -(1 << 30) <= obj < (1 << 30):
                self.byte("i")
                self.long(obj)
            else:
                # Bignums are objects, but never shared in RGSS data.
                self.count += 1
                self.byte("l")
                self.byte("+" if obj >= 0 else "-")
                v = abs(obj)
                n = (v.bit_length() + 15) // 16
                self.long(n)
                self.w(v.to_bytes(n * 2, "little"))
        elif isinstance(obj, float):
            if self._link(obj):
                return
            self._remember(obj)
            self.byte("f")
            self.bytes_(getattr(obj, "raw", b"") or _float_repr(obj))
        elif isinstance(obj, str):
            # A bare Python str is written as a UTF-8 Ruby string.
            s = RString(obj.encode("utf-8"), {"E": True})
            self.value(s)
        elif isinstance(obj, RString):
            if self._link(obj):
                return
            self._remember(obj)
            if obj.ivars:
                self.byte("I")
            self.byte('"')
            self.bytes_(obj.data)
            if obj.ivars:
                self.ivars(obj.ivars)
        elif isinstance(obj, list):
            if self._link(obj):
                return
            self._remember(obj)
            self.byte("[")
            self.long(len(obj))
            for v in obj:
                self.value(v)
        elif isinstance(obj, RHash):
            if self._link(obj):
                return
            self._remember(obj)
            self.byte("}" if obj.has_default else "{")
            self.long(len(obj.pairs))
            for k, v in obj.pairs:
                self.value(k)
                self.value(v)
            if obj.has_default:
                self.value(obj.default)
        elif isinstance(obj, RObject):
            if self._link(obj):
                return
            self._remember(obj)
            self.byte("o")
            self.symbol(obj.cls)
            self.ivars(obj.ivars)
        elif isinstance(obj, RUserDef):
            if self._link(obj):
                return
            self._remember(obj)
            if obj.ivars:
                self.byte("I")
            self.byte("u")
            self.symbol(obj.cls)
            self.bytes_(obj.data)
            if obj.ivars:
                self.ivars(obj.ivars)
        elif isinstance(obj, RUserMarshal):
            if self._link(obj):
                return
            self._remember(obj)
            self.byte("U")
            self.symbol(obj.cls)
            self.value(obj.obj)
        elif isinstance(obj, RStruct):
            if self._link(obj):
                return
            self._remember(obj)
            self.byte("S")
            self.symbol(obj.cls)
            self.long(len(obj.members))
            for k, v in obj.members:
                self.symbol(k)
                self.value(v)
        elif isinstance(obj, RRegexp):
            if self._link(obj):
                return
            self._remember(obj)
            if obj.ivars:
                self.byte("I")
            self.byte("/")
            self.bytes_(obj.source)
            self.byte(obj.options)
            if obj.ivars:
                self.ivars(obj.ivars)
        elif isinstance(obj, RIvarWrap):
            if self._link(obj):
                return
            self.byte("I")
            self._value_as(obj.obj, obj)
            self.ivars(obj.ivars)
        elif isinstance(obj, RExtended):
            if self._link(obj):
                return
            self.byte("e")
            self.symbol(obj.module)
            self._value_as(obj.obj, obj)
        elif isinstance(obj, RUClass):
            if self._link(obj):
                return
            self.byte("C")
            self.symbol(obj.cls)
            self._value_as(obj.obj, obj)
        elif isinstance(obj, RClassRef):
            if self._link(obj):
                return
            self._remember(obj)
            self.byte(obj.kind)
            self.bytes_(obj.name)
        elif isinstance(obj, RData):
            if self._link(obj):
                return
            self._remember(obj)
            self.byte("d")
            self.symbol(obj.cls)
            self.value(obj.obj)
        else:
            raise MarshalError(f"cannot dump {type(obj).__name__}")

    def _value_as(self, inner, outer) -> None:
        """Write ``inner``; links to it should resolve to ``outer``."""
        start = self.count
        self.value(inner)
        # The wrapper owns the index the inner object took.
        for key, idx in list(self.objects.items()):
            if idx == start and key == id(inner):
                self.objects[id(outer)] = idx
                self._keep.append(outer)


def _float_repr(f: float) -> bytes:
    if f != f:
        return b"nan"
    if f == float("inf"):
        return b"inf"
    if f == float("-inf"):
        return b"-inf"
    if f == 0.0:
        return b"-0" if str(f).startswith("-") else b"0"
    r = repr(float(f)).replace("e+", "e")
    if r.endswith(".0"):
        r = r[:-2]
    return r.encode("ascii")


def dumps(obj) -> bytes:
    w = _Writer()
    w.w(b"\x04\x08")
    w.value(obj)
    return w.out.getvalue()


def dump(obj, fp) -> None:
    fp.write(dumps(obj))
