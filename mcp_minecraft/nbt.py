"""Minimal NBT reader/writer (big-endian, Java Edition)."""
import struct, gzip, zlib, io, re

TAG_END, TAG_BYTE, TAG_SHORT, TAG_INT, TAG_LONG, TAG_FLOAT, TAG_DOUBLE, \
    TAG_BYTE_ARRAY, TAG_STRING, TAG_LIST, TAG_COMPOUND, TAG_INT_ARRAY, TAG_LONG_ARRAY = range(13)

NON_BMP = re.compile(r'[\U00010000-\U0010ffff]')


def _utf16_surrogates(match):
    code = ord(match[0]) - 0x10000
    return chr(0xD800 + (code >> 10)) + chr(0xDC00 + (code & 0x3FF))


def _write_utf(value):
    # Java DataOutput.writeUTF represents supplementary characters as two
    # UTF-16 units and uses the two-byte sequence C0 80 for U+0000.
    if not value.isascii():
        value = NON_BMP.sub(_utf16_surrogates, value)
    return value.encode('utf-8', 'surrogatepass').replace(b'\0', b'\xc0\x80')


def _read_utf(data):
    text = data.replace(b'\xc0\x80', b'\0').decode('utf-8', 'surrogatepass')
    if b'\xed' in data:
        text = text.encode('utf-16-le', 'surrogatepass').decode('utf-16-le', 'surrogatepass')
    return text


# ---- typed wrappers so writer knows exact tag types ----
class Byte(int): tag = TAG_BYTE
class Short(int): tag = TAG_SHORT
class Int(int): tag = TAG_INT
class Long(int): tag = TAG_LONG
class Float(float): tag = TAG_FLOAT
class Double(float): tag = TAG_DOUBLE
class String(str): tag = TAG_STRING
class ByteArray(bytes): tag = TAG_BYTE_ARRAY
class IntArray(list): tag = TAG_INT_ARRAY
class LongArray(list): tag = TAG_LONG_ARRAY
class Compound(dict): tag = TAG_COMPOUND


class List(list):
    tag = TAG_LIST

    def __init__(self, elem_tag, items=()):
        super().__init__(items)
        self.elem_tag = elem_tag


def tag_of(v):
    if hasattr(v, 'tag'):
        return v.tag
    if isinstance(v, bool):
        return TAG_BYTE
    if isinstance(v, int):
        return TAG_INT
    if isinstance(v, float):
        return TAG_DOUBLE
    if isinstance(v, str):
        return TAG_STRING
    if isinstance(v, dict):
        return TAG_COMPOUND
    raise TypeError(f"Can't infer tag for {type(v)} {v!r}")


# ---------------- reading ----------------
class _R:
    def __init__(self, data):
        self.b = data
        self.p = 0

    def take(self, n):
        if n < 0 or self.p + n > len(self.b):
            raise ValueError(f'Invalid or truncated NBT field at offset {self.p}')
        v = self.b[self.p:self.p + n]
        self.p += n
        return v

    def u(self, fmt):
        s = struct.calcsize(fmt)
        return struct.unpack('>' + fmt, self.take(s))[0]

    def string(self):
        n = self.u('H')
        return _read_utf(self.take(n))

    def payload(self, t):
        if t == TAG_BYTE: return Byte(self.u('b'))
        if t == TAG_SHORT: return Short(self.u('h'))
        if t == TAG_INT: return Int(self.u('i'))
        if t == TAG_LONG: return Long(self.u('q'))
        if t == TAG_FLOAT: return Float(self.u('f'))
        if t == TAG_DOUBLE: return Double(self.u('d'))
        if t == TAG_BYTE_ARRAY:
            n = self.u('i'); return ByteArray(self.take(n))
        if t == TAG_STRING: return String(self.string())
        if t == TAG_LIST:
            et = self.u('b'); n = self.u('i')
            return List(et, [self.payload(et) for _ in range(n)])
        if t == TAG_COMPOUND:
            c = Compound()
            while True:
                tt = self.u('b')
                if tt == TAG_END:
                    return c
                name = self.string()
                c[name] = self.payload(tt)
        if t == TAG_INT_ARRAY:
            n = self.u('i'); return IntArray(struct.unpack(f'>{n}i', self.take(4 * n)))
        if t == TAG_LONG_ARRAY:
            n = self.u('i'); return LongArray(struct.unpack(f'>{n}q', self.take(8 * n)))
        raise ValueError(f'bad tag {t}')


def loads(data):
    r = _R(data)
    t = r.u('b')
    name = r.string()
    return name, r.payload(t)


def load_file(path):
    with open(path, 'rb') as f:
        data = f.read()
    if data[:2] == b'\x1f\x8b':
        data = gzip.decompress(data)
    return loads(data)


# ---------------- writing ----------------
def _wp(out, t, v):
    if t == TAG_BYTE: out.write(struct.pack('>b', int(v)))
    elif t == TAG_SHORT: out.write(struct.pack('>h', v))
    elif t == TAG_INT: out.write(struct.pack('>i', v))
    elif t == TAG_LONG: out.write(struct.pack('>q', v))
    elif t == TAG_FLOAT: out.write(struct.pack('>f', v))
    elif t == TAG_DOUBLE: out.write(struct.pack('>d', v))
    elif t == TAG_BYTE_ARRAY:
        out.write(struct.pack('>i', len(v))); out.write(bytes(v))
    elif t == TAG_STRING:
        raw = _write_utf(v)
        if len(raw) > 65535:
            raise ValueError('NBT string exceeds 65535 encoded bytes')
        out.write(struct.pack('>H', len(raw)))
        out.write(raw)
    elif t == TAG_LIST:
        et = v.elem_tag if isinstance(v, List) else (tag_of(v[0]) if v else TAG_END)
        out.write(struct.pack('>bi', et if v else (et if isinstance(v, List) else TAG_END), len(v)))
        for x in v:
            _wp(out, et, x)
    elif t == TAG_COMPOUND:
        for k, x in v.items():
            tt = tag_of(x)
            out.write(struct.pack('>b', tt))
            _wp(out, TAG_STRING, k)
            _wp(out, tt, x)
        out.write(b'\x00')
    elif t == TAG_INT_ARRAY:
        out.write(struct.pack(f'>i{len(v)}i', len(v), *v))
    elif t == TAG_LONG_ARRAY:
        out.write(struct.pack(f'>i{len(v)}q', len(v), *v))
    else:
        raise ValueError(t)


def dumps(root, name=''):
    out = io.BytesIO()
    out.write(b'\x0a')
    _wp(out, TAG_STRING, name)
    _wp(out, TAG_COMPOUND, root)
    return out.getvalue()


def save_file(path, root, name=''):
    with open(path, 'wb') as f:
        f.write(gzip.compress(dumps(root, name)))


# ---------------- region files ----------------
def region_slots(region_path):
    """Local coordinates of the allocated entries in an Anvil location table."""
    with open(region_path, 'rb') as source:
        header = source.read(4096)
    if len(header) != 4096:
        raise ValueError('truncated region location table')
    return [(i & 31, i >> 5) for i, (entry,) in enumerate(struct.iter_unpack('>I', header)) if entry]


def chunk_payload(region_path, cx, cz):
    """Read the stored compression byte and compressed chunk payload."""
    i = (cx & 31) + (cz & 31) * 32
    with open(region_path, 'rb') as f:
        f.seek(i * 4)
        entry = f.read(4)
        if len(entry) != 4:
            raise ValueError('truncated region location table')
        offset = int.from_bytes(entry[:3], 'big')
        if offset == 0 and entry[3] == 0:
            return None
        if offset < 2 or entry[3] == 0:
            raise ValueError('invalid chunk sector location')
        f.seek(offset * 4096)
        header = f.read(5)
        length = int.from_bytes(header[:4], 'big')
        if len(header) != 5 or not 1 <= length <= entry[3] * 4096 - 4:
            raise ValueError('invalid or truncated chunk payload header')
        comp = header[4]
        raw = f.read(length - 1)
        if len(raw) != length - 1:
            raise ValueError('truncated chunk payload')
    return bytes((comp,)) + raw


def decode_chunk(payload):
    if payload is None:
        return None
    comp, raw = payload[0], payload[1:]
    if comp == 2:
        raw = zlib.decompress(raw)
    elif comp == 1:
        raw = gzip.decompress(raw)
    elif comp == 3:
        pass
    else:
        raise ValueError(f'compression {comp}')
    return loads(raw)[1]


def read_chunk(region_path, cx, cz):
    return decode_chunk(chunk_payload(region_path, cx, cz))


def write_region(path, chunks, timestamp=0):
    """chunks: dict[(lx,lz)] -> bytes (uncompressed NBT)"""
    header = bytearray(8192)
    body = bytearray()
    sector = 2
    for (lx, lz), raw in chunks.items():
        comp = zlib.compress(raw, 6)
        payload = struct.pack('>ib', len(comp) + 1, 2) + comp
        pad = (-len(payload)) % 4096
        payload += b'\x00' * pad
        n = len(payload) // 4096
        i = lx + lz * 32
        header[i * 4:i * 4 + 3] = sector.to_bytes(3, 'big')
        header[i * 4 + 3] = n
        header[4096 + i * 4:4096 + i * 4 + 4] = struct.pack('>i', timestamp)
        body += payload
        sector += n
    with open(path, 'wb') as f:
        f.write(header)
        f.write(body)


def pretty(v, ind=0, maxlist=6):
    sp = '  ' * ind
    if isinstance(v, dict):
        lines = []
        for k, x in v.items():
            if isinstance(x, (dict, list)) and not isinstance(x, (IntArray, LongArray)):
                lines.append(f'{sp}{k} ({type(x).__name__}):')
                lines.append(pretty(x, ind + 1, maxlist))
            else:
                s = repr(x)
                if len(s) > 100: s = s[:100] + '...'
                lines.append(f'{sp}{k} ({type(x).__name__}) = {s}')
        return '\n'.join(lines)
    if isinstance(v, list):
        lines = []
        for j, x in enumerate(v[:maxlist]):
            if isinstance(x, (dict, list)):
                lines.append(f'{sp}[{j}]:')
                lines.append(pretty(x, ind + 1, maxlist))
            else:
                lines.append(f'{sp}[{j}] = {x!r}')
        if len(v) > maxlist:
            lines.append(f'{sp}... ({len(v)} items)')
        return '\n'.join(lines)
    return sp + repr(v)
