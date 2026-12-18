"""Read DWG drawing files (R13 to R2018+, i.e. AC1012 to AC1032) with the Python standard library only.

Written from the Open Design Alliance's public "Open Design Specification for .dwg files" and the
MIT-licensed ACadSharp reader (Copyright (c) 2021 Albert Domenech), which was used as a reference for
the byte layout. No GPL code was used.

The reader returns a cadmodel.Drawing: layers, text styles, line types, blocks with their entities and
paper-space layouts. Only what is needed to view, print and extract a drawing is decoded; other objects
are counted so the report can say what was skipped.
"""
import struct
import zlib  # noqa: F401  (kept for parity with other readers; not used)

from cadmodel import Drawing, Layer, Block, Layout, TextStyle, LineType, Entity

VERSIONS = {
    "AC1012": "R13", "AC1014": "R14", "AC1015": "R2000", "AC1018": "R2004", "AC1021": "R2007",
    "AC1024": "R2010", "AC1027": "R2013", "AC1032": "R2018",
    "AC1009": "R11/R12", "AC1006": "R10", "AC1004": "R9", "AC1003": "R2.6", "AC1002": "R2.5",
    "AC2.10": "R2.10", "AC1.50": "R2.05", "AC1.40": "R1.40", "AC1.2": "R1.2", "MC0.0": "R1.0",
}
ORDER = ["AC1012", "AC1014", "AC1015", "AC1018", "AC1021", "AC1024", "AC1027", "AC1032"]

CODEPAGES = ["cp1252", "ascii", "latin-1", "iso8859-2", "iso8859-3", "iso8859-4", "iso8859-5", "iso8859-6",
             "iso8859-7", "iso8859-8", "iso8859-9", "cp437", "cp850", "cp852", "cp855", "cp857", "cp860",
             "cp861", "cp863", "cp864", "cp865", "cp869", "shift_jis", "mac_roman", "big5", "cp949", "johab",
             "cp866", "cp1250", "cp1251", "cp1252", "gb2312", "cp1253", "cp1254", "cp1255", "cp1256", "cp1257",
             "cp874", "cp932", "gbk", "cp949", "cp950", "johab", "utf-16-le"]

def _magic(n):
    seed, out = 1, bytearray()
    for _ in range(n):
        seed = (seed * 0x343FD + 0x269EC3) & 0xFFFFFFFF
        out.append((seed >> 16) & 0xFF)
    return bytes(out)


MAGIC18 = _magic(0x6C)

SENT_CLASSES = bytes([0x8D, 0xA1, 0xC4, 0xB8, 0xC4, 0xA9, 0xF8, 0xC5, 0xC0, 0xDC, 0xF4, 0x5F, 0xE7, 0xCF, 0xB6, 0x8A])

# Fixed object type numbers.
T = dict(TEXT=1, ATTRIB=2, ATTDEF=3, BLOCK=4, ENDBLK=5, SEQEND=6, INSERT=7, MINSERT=8, VERTEX_2D=10,
         VERTEX_3D=11, VERTEX_MESH=12, VERTEX_PFACE=13, VERTEX_PFACE_FACE=14, POLYLINE_2D=15, POLYLINE_3D=16,
         ARC=17, CIRCLE=18, LINE=19, DIM_ORDINATE=20, DIM_LINEAR=21, DIM_ALIGNED=22, DIM_ANG3PT=23,
         DIM_ANG2LN=24, DIM_RADIUS=25, DIM_DIAMETER=26, POINT=27, FACE3D=28, POLYLINE_PFACE=29,
         POLYLINE_MESH=30, SOLID=31, TRACE=32, SHAPE=33, VIEWPORT=34, ELLIPSE=35, SPLINE=36, REGION=37,
         SOLID3D=38, BODY=39, RAY=40, XLINE=41, DICTIONARY=42, OLEFRAME=43, MTEXT=44, LEADER=45, TOLERANCE=46,
         MLINE=47, BLOCK_CONTROL=48, BLOCK_HEADER=49, LAYER_CONTROL=50, LAYER=51, STYLE_CONTROL=52, STYLE=53,
         LTYPE_CONTROL=56, LTYPE=57, VIEW_CONTROL=60, VIEW=61, UCS_CONTROL=62, UCS=63, VPORT_CONTROL=64,
         VPORT=65, APPID_CONTROL=66, APPID=67, DIMSTYLE_CONTROL=68, DIMSTYLE=69, VP_ENT_HDR_CTRL=70,
         VP_ENT_HDR=71, GROUP=72, MLINESTYLE=73, OLE2FRAME=74, DUMMY=75, LONG_TRANSACTION=76, LWPOLYLINE=77,
         HATCH=78, XRECORD=79, PLACEHOLDER=80, VBA_PROJECT=81, LAYOUT=82, PROXY_ENTITY=0x1F2,
         PROXY_OBJECT=0x1F3)
TNAME = {v: k for k, v in T.items()}
ENTITY_TYPES = set(range(1, 48)) - {42} | {77, 78, 74, 0x1F2}
DIM_TYPES = {20, 21, 22, 23, 24, 25, 26}
DIM_KIND = {20: "ordinate", 21: "linear", 22: "aligned", 23: "angular3p", 24: "angular", 25: "radius",
            26: "diameter"}


class DwgError(Exception):
    pass


# --------------------------------------------------------------------------------------------- bit reader
class Bits:
    """Bit-level reader over a bytes object. Positions are in bits."""
    __slots__ = ("d", "pos", "v", "n")

    def __init__(self, data, pos=0, ver=0):
        self.d = data
        self.pos = pos
        self.v = ver          # index into ORDER (0 = R13)
        self.n = len(data) * 8

    def bits(self, k):
        p = self.pos
        if p < 0 or p + k > self.n:
            raise DwgError("read past the end of the data")
        i = p >> 3
        off = p & 7
        nb = (off + k + 7) >> 3
        val = int.from_bytes(self.d[i:i + nb], "big")
        val >>= nb * 8 - off - k
        self.pos = p + k
        return val & ((1 << k) - 1)

    def b(self):
        return self.bits(1)

    def bb(self):
        return self.bits(2)

    def b3(self):
        return self.bits(3)

    def raw(self, k):
        if k <= 0:
            return b""
        if not (self.pos & 7):
            i = self.pos >> 3
            if self.pos + 8 * k > self.n:
                raise DwgError("read past the end of the data")
            self.pos += 8 * k
            return bytes(self.d[i:i + k])
        return self.bits(8 * k).to_bytes(k, "big")

    def rc(self):
        return self.bits(8)

    def rs(self):
        return int.from_bytes(self.raw(2), "little")

    def rss(self):
        return int.from_bytes(self.raw(2), "little", signed=True)

    def rl(self):
        return int.from_bytes(self.raw(4), "little", signed=True)

    def rd(self):
        return struct.unpack("<d", self.raw(8))[0]

    def bs(self):
        c = self.bb()
        if c == 0:
            return int.from_bytes(self.raw(2), "little", signed=True)
        if c == 1:
            return self.rc()
        if c == 2:
            return 0
        return 256

    def bl(self):
        c = self.bb()
        if c == 0:
            return int.from_bytes(self.raw(4), "little", signed=True)
        if c == 1:
            return self.rc()
        if c == 2:
            return 0
        raise DwgError("bad bit long")

    def bll(self):
        n = self.b3()
        return int.from_bytes(self.raw(n), "little") if n else 0

    def bd(self):
        c = self.bb()
        if c == 0:
            return self.rd()
        if c == 1:
            return 1.0
        if c == 2:
            return 0.0
        raise DwgError("bad bit double")

    def dd(self, default):
        c = self.bb()
        if c == 0:
            return default
        arr = bytearray(struct.pack("<d", default))
        if c == 1:
            arr[0:4] = self.raw(4)
        elif c == 2:
            x = self.raw(6)
            arr[4:6] = x[0:2]
            arr[0:4] = x[2:6]
        else:
            return self.rd()
        return struct.unpack("<d", bytes(arr))[0]

    def p2(self):
        return (self.bd(), self.bd())

    def p3(self):
        return (self.bd(), self.bd(), self.bd())

    def r2(self):
        return (self.rd(), self.rd())

    def r3(self):
        return (self.rd(), self.rd(), self.rd())

    def be(self):
        if self.v >= 2 and self.b():
            return (0.0, 0.0, 1.0)
        return self.p3()

    def bt(self):
        if self.v >= 2 and self.b():
            return 0.0
        return self.bd()

    def mc(self):
        val, shift = 0, 0
        while True:
            c = self.rc()
            val |= (c & 0x7F) << shift
            shift += 7
            if not c & 0x80:
                return val
            if shift > 63:
                raise DwgError("bad modular char")

    def smc(self):
        val, shift = 0, 0
        while True:
            c = self.rc()
            if c & 0x80:
                val |= (c & 0x7F) << shift
                shift += 7
                if shift > 63:
                    raise DwgError("bad modular char")
            else:
                val |= (c & 0x3F) << shift
                return -val if c & 0x40 else val

    def ms(self):
        val, shift = 0, 0
        while True:
            lo, hi = self.rc(), self.rc()
            val |= (lo | ((hi & 0x7F) << 8)) << shift
            shift += 15
            if not hi & 0x80:
                return val
            if shift > 60:
                raise DwgError("bad modular short")

    def h(self, ref=0):
        form = self.rc()
        code, cnt = form >> 4, form & 15
        if cnt > 8:
            raise DwgError("bad handle")
        val = int.from_bytes(self.raw(cnt), "big") if cnt else 0
        if code <= 5:
            return val
        if code == 6:
            return ref + 1
        if code == 8:
            return ref - 1
        if code == 0xA:
            return ref + val
        if code == 0xC:
            return ref - val
        raise DwgError("bad handle code")

    def ot(self):
        """Object type: BS before R2010, a packed 2-bit form from R2010."""
        if self.v >= 5:
            c = self.bb()
            if c == 0:
                return self.rc()
            if c == 1:
                return 0x1F0 + self.rc()
            return self.rs()
        return self.bs()


# ------------------------------------------------------------------------------------------- decompressors
def lz18(d, i, out_len=None):
    """R2004 LZ77 variant. d is a bytes object, i the start offset. Returns bytearray."""
    out = bytearray()

    def literal_count(code):
        nonlocal i
        low = code & 0x0F
        if low == 0:
            while d[i] == 0:
                low += 0xFF
                i += 1
            low += 0x0F + d[i]
            i += 1
        return low

    def cbytes(op, valid):
        nonlocal i
        n = op & valid
        if n == 0:
            while d[i] == 0:
                n += 0xFF
                i += 1
            n += d[i] + valid
            i += 1
        return n + 2

    op = d[i]
    i += 1
    if op > 0x11:
        cnt = op - 17
        out += d[i:i + cnt]
        i += cnt
        op = d[i]
        i += 1
    if (op & 0xF0) == 0:
        cnt = literal_count(op) + 3
        out += d[i:i + cnt]
        i += cnt
        op = d[i]
        i += 1
    while op != 0x11:
        if op < 0x10 or op >= 0x40:
            n = (op >> 4) - 1
            op2 = d[i]
            i += 1
            off = (((op >> 2) & 3) | (op2 << 2)) + 1
        elif op < 0x20:
            n = cbytes(op, 7)
            off = (op & 8) << 11
            b1 = d[i]
            off |= b1 >> 2
            off |= d[i + 1] << 6
            i += 2
            off += 0x4000
            op = b1
        else:
            n = cbytes(op, 0x1F)
            b1 = d[i]
            off = (b1 >> 2) | (d[i + 1] << 6)
            i += 2
            off += 1
            op = b1
        start = len(out) - off
        if start < 0 or (out_len is not None and len(out) + n > out_len + 4096):
            raise DwgError("bad compressed data")
        if off >= n:
            out += out[start:start + n]
        else:
            for k in range(n):
                out.append(out[start + k])
        lit = op & 3
        if lit == 0:
            op = d[i]
            i += 1
            if (op & 0xF0) == 0:
                lit = literal_count(op) + 3
        if lit:
            out += d[i:i + lit]
            i += lit
            op = d[i]
            i += 1
        if out_len and len(out) > out_len + 4096:
            raise DwgError("compressed data too long")
    return out


# R2007 literal copy shuffles bytes in a fixed order. Each entry: list of (kind, src_off, dst_off).
def _c(*ops):
    return ops


_C21 = [None,
        _c((1, 0, 0)), _c((2, 0, 0)), _c((3, 0, 0)), _c((4, 0, 0)),
        _c((1, 4, 0), (4, 0, 1)),
        _c((1, 5, 0), (4, 1, 1), (1, 0, 5)),
        _c((2, 5, 0), (4, 1, 2), (1, 0, 6)),
        _c((8, 0, 0)),
        _c((1, 8, 0), (8, 0, 1)),
        _c((1, 9, 0), (8, 1, 1), (1, 0, 9)),
        _c((2, 9, 0), (8, 1, 2), (1, 0, 10)),
        _c((4, 8, 0), (8, 0, 4)),
        _c((1, 12, 0), (4, 8, 1), (8, 0, 5)),
        _c((1, 13, 0), (4, 9, 1), (8, 1, 5), (1, 0, 13)),
        _c((2, 13, 0), (4, 9, 2), (8, 1, 6), (1, 0, 14)),
        _c((16, 0, 0)),
        _c((8, 9, 0), (1, 8, 8), (8, 0, 9)),
        _c((1, 17, 0), (16, 1, 1), (1, 0, 17)),
        _c((3, 16, 0), (16, 0, 3)),
        _c((4, 16, 0), (8, 8, 4), (8, 0, 12)),
        _c((1, 20, 0), (4, 16, 1), (8, 8, 5), (8, 0, 13)),
        _c((2, 20, 0), (4, 16, 2), (8, 8, 6), (8, 0, 14)),
        _c((3, 20, 0), (4, 16, 3), (8, 8, 7), (8, 0, 15)),
        _c((8, 16, 0), (16, 0, 8)),
        _c((8, 17, 0), (1, 16, 8), (16, 0, 9)),
        _c((1, 25, 0), (8, 17, 1), (1, 16, 9), (16, 0, 10)),
        _c((2, 25, 0), (8, 17, 2), (1, 16, 10), (16, 0, 11)),
        _c((4, 24, 0), (8, 16, 4), (8, 8, 12), (8, 0, 20)),
        _c((1, 28, 0), (4, 24, 1), (8, 16, 5), (8, 8, 13), (8, 0, 21)),
        _c((2, 28, 0), (4, 24, 2), (8, 16, 6), (8, 8, 14), (8, 0, 22)),
        _c((1, 30, 0), (4, 26, 1), (8, 18, 5), (8, 10, 13), (8, 2, 21), (2, 0, 29))]


def _cp(kind, src, si, dst, di):
    if kind == 1:
        dst[di] = src[si]
    elif kind == 2:
        dst[di] = src[si + 1]
        dst[di + 1] = src[si]
    elif kind == 3:
        dst[di] = src[si + 2]
        dst[di + 1] = src[si + 1]
        dst[di + 2] = src[si]
    elif kind == 4:
        dst[di:di + 4] = src[si:si + 4]
    elif kind == 8:
        dst[di:di + 8] = src[si:si + 8]
    else:  # 16
        dst[di:di + 8] = src[si + 8:si + 16]
        dst[di + 8:di + 16] = src[si:si + 8]


def lz21(src, start, length, out_len):
    dst = bytearray(out_len + 64)
    st = {"i": start, "len": 0, "off": 0, "op": 0}
    end = start + length

    def literal(si, di, n):
        while n >= 32:
            for so, do in ((24, 0), (28, 4), (16, 8), (20, 12), (8, 16), (12, 20), (0, 24), (4, 28)):
                dst[di + do:di + do + 4] = src[si + so:si + so + 4]
            si += 32
            di += 32
            n -= 32
        if n > 0:
            for kind, so, do in _C21[n]:
                _cp(kind, src, si + so, dst, di + do)

    def instr():
        op = st["op"]
        i = st["i"]
        hi = op >> 4
        if hi == 0:
            ln = (op & 0xF) + 0x13
            off = src[i]
            op = src[i + 1]
            i += 2
            ln = ((op >> 3) & 0x10) + ln
            off = ((op & 0x78) << 5) + 1 + off
        elif hi == 1:
            ln = (op & 0xF) + 3
            off = src[i]
            op = src[i + 1]
            i += 2
            off = ((op & 0xF8) << 5) + 1 + off
        elif hi == 2:
            off = src[i] | ((src[i + 1] << 8) & 0xFF00)
            i += 2
            ln = op & 7
            if (op & 8) == 0:
                op = src[i]
                i += 1
                ln = (op & 0xF8) + ln
            else:
                off += 1
                ln = (src[i] << 3) + ln
                op = src[i + 1]
                i += 2
                ln = ((op & 0xF8) << 8) + ln + 0x100
        else:
            ln = op >> 4
            off = op & 15
            op = src[i]
            i += 1
            off = ((op & 0xF8) << 1) + off + 1
        st.update(i=i, len=ln, off=off, op=op)

    di = 0
    st["op"] = src[st["i"]]
    st["i"] += 1
    if st["i"] >= end:
        return bytes(dst[:out_len])
    if (st["op"] & 0xF0) == 0x20:
        st["i"] += 3
        st["len"] = src[st["i"] - 1] & 7
    while st["i"] < end:
        if st["len"] == 0:
            ln = st["op"] + 8
            if ln == 0x17:
                n = src[st["i"]]
                st["i"] += 1
                ln += n
                if n == 0xFF:
                    while True:
                        n = src[st["i"]] | (src[st["i"] + 1] << 8)
                        st["i"] += 2
                        ln += n
                        if n != 0xFFFF:
                            break
            st["len"] = ln
        literal(st["i"], di, st["len"])
        st["i"] += st["len"]
        di += st["len"]
        if st["i"] >= end:
            break
        st["len"] = 0
        st["op"] = src[st["i"]]
        st["i"] += 1
        instr()
        while True:
            s = di - st["off"]
            for k in range(st["len"]):
                dst[di + k] = dst[s + k]
            di += st["len"]
            st["len"] = st["op"] & 7
            if st["len"] != 0 or st["i"] >= end:
                break
            st["op"] = src[st["i"]]
            st["i"] += 1
            if st["op"] >> 4 == 0:
                break
            if st["op"] >> 4 == 15:
                st["op"] &= 15
            instr()
    return bytes(dst[:out_len])


def rs_decode(enc, out_len, factor, block):
    """De-interleave Reed-Solomon coded data (no error correction)."""
    out = bytearray(out_len)
    idx, remaining = 0, out_len
    for i in range(factor):
        c = i
        if i < len(enc):
            size = min(remaining, block)
            remaining -= size
            for _ in range(size):
                out[idx] = enc[c] if c < len(enc) else 0
                idx += 1
                c += factor
    return bytes(out)


# ---------------------------------------------------------------------------------------------- the reader
class DwgReader:
    def __init__(self, data, name="drawing.dwg"):
        self.data = data
        self.name = name
        self.notes = []
        tag = data[:6].decode("latin-1", "replace")
        self.tag = tag
        if tag not in VERSIONS:
            if data[:4] == b"%PDF":
                raise DwgError("this is a PDF, not a DWG")
            if data[:22].strip().startswith(b"0") or b"SECTION" in data[:200]:
                raise DwgError("this looks like a DXF file, not a DWG")
            if data[:2] == b"PK":
                raise DwgError("this is a zip file, not a DWG")
            raise DwgError("not a DWG file (no AC10xx version tag at the start)")
        if tag not in ORDER:
            raise DwgError("DWG version %s (%s) is too old for this reader; open and re-save it in a newer CAD "
                           "program, or save it as DXF" % (tag, VERSIONS[tag]))
        self.v = ORDER.index(tag)
        self.enc = "cp1252"
        self.sections = {}
        self.maint = 0

    # version helpers
    @property
    def r13_14(self):
        return self.v <= 1

    def bits(self, data, pos=0):
        return Bits(data, pos, self.v)

    # ---------------------------------------------------------------- file headers and sections
    def read_sections(self):
        d = self.data
        if self.v <= 2:
            cp = struct.unpack_from("<H", d, 0x13)[0]
            self.enc = CODEPAGES[cp] if cp < len(CODEPAGES) else "cp1252"
            n = struct.unpack_from("<i", d, 0x15)[0]
            recs = {}
            for k in range(n):
                num, seek, size = struct.unpack_from("<Bii", d, 0x19 + 9 * k)
                recs[num] = (seek, size)
            names = {0: "AcDb:Header", 1: "AcDb:Classes", 2: "AcDb:Handles", 3: "AcDb:ObjFreeSpace",
                     4: "AcDb:Template", 5: "AcDb:AuxHeader"}
            for num, (seek, size) in recs.items():
                if num in names:
                    self.sections[names[num]] = (seek, size)
            self.objects = d
            self.preview_addr = struct.unpack_from("<i", d, 0x0D)[0]
            return
        self.maint = d[0x0B]
        self.preview_addr = struct.unpack_from("<i", d, 0x0D)[0]
        cp = struct.unpack_from("<H", d, 0x13)[0]
        self.enc = CODEPAGES[cp] if cp < len(CODEPAGES) else "cp1252"
        sec_type = struct.unpack_from("<i", d, 0x18)[0]
        if sec_type & 2 and self.v >= 3:
            self.notes.append("The drawing is password-protected (encrypted properties)")
        if self.v == 4:
            self._sections21()
        else:
            self._sections18()

    def _cap(self, *sizes):
        """Sizes read from the file decide allocations; a damaged or crafted file must not claim gigabytes."""
        limit = 64 * len(self.data) + (1 << 20)
        for n in sizes:
            if n < 0 or n > limit:
                raise DwgError("damaged DWG: a size inside the file is impossible for its length")
        return sizes[0]

    def _sections18(self):
        d = self.data
        hdr = bytes(a ^ b for a, b in zip(d[0x80:0x80 + 0x6C], MAGIC18))
        if hdr[:11] != b"AcFssFcAJMB":
            raise DwgError("damaged DWG: the file header check failed")
        (section_map_id,) = struct.unpack_from("<I", hdr, 0x5C)
        (page_map_addr,) = struct.unpack_from("<Q", hdr, 0x54)
        page_map_addr += 0x100
        _t, dsize, csize, _ct, _ck = struct.unpack_from("<iiiii", d, page_map_addr)
        pm = lz18(d, page_map_addr + 20, self._cap(dsize))
        pages = {}
        total = 0x100
        i = 0
        while i + 8 <= len(pm):
            num, size = struct.unpack_from("<ii", pm, i)
            i += 8
            if num >= 0:
                pages[num] = total
            else:
                i += 16
            total += size
        if section_map_id not in pages:
            raise DwgError("damaged DWG: section map missing")
        p = pages[section_map_id]
        _t, dsize, csize, _ct, _ck = struct.unpack_from("<iiiii", d, p)
        sm = lz18(d, p + 20, self._cap(dsize))
        ndesc = struct.unpack_from("<i", sm, 0)[0]
        i = 20
        for _ in range(ndesc):
            size, pcount, maxsize, _u, compressed, _sid, encrypted = struct.unpack_from("<Qiiiiii", sm, i)
            name = sm[i + 32:i + 96].split(b"\0")[0].decode("latin-1")
            i += 96
            plist = []
            for _p in range(pcount):
                pnum, dsz, off = struct.unpack_from("<iiQ", sm, i)
                i += 16
                plist.append((pnum, dsz, off))
            self.sections[name] = ("18", size, maxsize, compressed, encrypted, plist, pages)

    def _get18(self, name):
        info = self.sections.get(name)
        if not info:
            return None
        _k, size, maxsize, compressed, encrypted, plist, pages = info
        d = self.data
        out = bytearray(self._cap(size, maxsize))
        for pnum, csize, off in plist:
            if pnum not in pages:
                continue
            seek = pages[pnum]
            mask = 0x4164536B ^ seek
            h = [x ^ mask for x in struct.unpack_from("<8I", d, seek)]
            comp = h[2]
            start = seek + 32
            if compressed == 2:
                buf = lz18(d, start, maxsize)
            else:
                buf = d[start:start + comp]
            buf = bytes(buf[:maxsize])
            end = min(off + len(buf), size)
            if off < size:
                out[off:end] = buf[:end - off]
        return bytes(out)

    def _sections21(self):
        d = self.data
        raw = d[0x80:0x80 + 0x400]
        dec = rs_decode(raw, 3 * 239, 3, 239)
        comp_len = struct.unpack_from("<i", dec, 24)[0]
        if comp_len < 0:
            meta = dec[32:32 + 0x110]
        else:
            meta = lz21(dec, 32, comp_len, 0x110)
        q = struct.unpack_from("<34Q", meta, 0)
        pages_map_off, pages_map_csize, pages_map_usize, pages_map_cf = q[7], q[10], q[11], q[3]
        sect_map_csize, sect_map_id, sect_map_usize, sect_map_cf = q[22], q[24], q[25], q[27]

        def page_buffer(offset, csize, usize, cf, block):
            v = (self._cap(csize, usize) + 7) & ~7
            total = self._cap(v * cf)
            factor = (total + block - 1) // block
            length = factor * 255
            start = 0x480 + offset
            enc = d[start:start + length]
            comp = rs_decode(enc, total, factor, block)
            return lz21(comp, 0, csize, usize)

        pm = page_buffer(pages_map_off, pages_map_csize, pages_map_usize, pages_map_cf, 0xEF)
        pages = {}
        off = 0
        for k in range(0, len(pm) - 15, 16):
            size, pid = struct.unpack_from("<qq", pm, k)
            pages[abs(pid)] = (off, size)
            off += size
        if sect_map_id not in pages:
            raise DwgError("damaged DWG: section map missing")
        sm = page_buffer(pages[sect_map_id][0], sect_map_csize, sect_map_usize, sect_map_cf, 239)
        i = 0
        while i + 64 <= len(sm):
            dsize, maxsize, encr, _hash, nlen, _u, encoding, npages = struct.unpack_from("<QQQQqQQQ", sm, i)
            i += 64
            name = ""
            if nlen > 0:
                name = sm[i:i + nlen].decode("utf-16-le", "replace").replace("\0", "")
                i += nlen
            plist = []
            for _p in range(npages):
                poff, psize, pid, pusize, pcsize, _ck, _crc = struct.unpack_from("<QqqQQQQ", sm, i)
                i += 56
                plist.append((poff, psize, pid, pusize, pcsize))
            if name:
                self.sections[name] = ("21", dsize, maxsize, encoding, plist, pages)

    def _get21(self, name):
        info = self.sections.get(name)
        if not info:
            return None
        _k, dsize, maxsize, encoding, plist, pages = info
        d = self.data
        out = bytearray()
        for poff, psize, pid, pusize, pcsize in plist:
            self._cap(poff, pusize, pcsize)
            if len(out) < poff:
                out += bytes(poff - len(out))
            if pid not in pages:
                out += bytes(pusize)
                continue
            seek, size = pages[pid]
            pb = d[seek + 0x480: seek + 0x480 + size]
            if encoding == 4:
                v = (pcsize + 7) & ~7
                factor = (v + 251 - 1) // 251
                pb = rs_decode(pb, factor * 251, factor, 251)
            if pcsize != pusize:
                pb = lz21(pb, 0, pcsize, pusize)
            out += pb[:pusize]
        return bytes(out[:dsize]) if dsize else bytes(out)

    def section(self, name):
        if self.v <= 2:
            rec = self.sections.get(name)
            if not rec:
                return None, 0
            return self.data, rec[0]
        buf = self._get21(name) if self.v == 4 else self._get18(name)
        return buf, 0

    # ---------------------------------------------------------------- classes and handle map
    def read_classes(self):
        self.classes = {}
        buf, start = self.section("AcDb:Classes")
        if not buf:
            return
        if buf[start:start + 16] != SENT_CLASSES:
            self.notes.append("class list damaged; some custom objects may be skipped")
            return
        r = self.bits(buf, (start + 16) * 8)
        size = r.rl()
        if (self.v >= 5 and self.maint > 3) or self.v > 6:
            r.rl()
        end_bits = r.pos + size * 8
        txt = r
        if self.v >= 4:
            flag_pos = r.pos + r.rl() - 1
            saved = r.pos
            end_bits = set_by_flag(r, flag_pos)
            txt = Bits(buf, 0, self.v)
            txt.pos = end_bits
            r.pos = saved
            r.bl()
            r.b()
        if self.v == 3:
            r.bs()
            r.rc()
            r.rc()
            r.b()
        while r.pos < end_bits - 8:
            try:
                num = r.bs()
                r.bs()
                tv(txt, self)
                tv(txt, self)
                dxf = tv(txt, self)
                r.b()
                item = r.bs()
                if self.v >= 3:
                    r.bl()
                    r.bl()
                    r.bl()
                    r.bl()
                    r.bl()
            except DwgError:
                break
            self.classes[num] = (dxf.upper(), item == 0x1F2)

    def read_handles(self):
        buf, start = self.section("AcDb:Handles")
        hmap = {}
        if not buf:
            raise DwgError("damaged DWG: object map missing")
        i = start
        n = len(buf)
        while i + 2 <= n:
            size = (buf[i] << 8) | buf[i + 1]
            i += 2
            if size == 2:
                break
            r = self.bits(buf, i * 8)
            last = i + min(size - 2, 2032)
            if size < 2 or last > n:
                self.notes.append("the object map ends early; objects after that point were not found")
                break
            h, loc = 0, 0
            try:
                while r.pos < last * 8:
                    off = r.mc()
                    h += off
                    loc += r.smc()
                    if off > 0:
                        hmap[h] = loc
            except DwgError:
                self.notes.append("part of the object map is damaged")
                break
            i = last + 2
        self.hmap = hmap

    # ---------------------------------------------------------------- objects
    def read(self):
        self.read_sections()
        self.read_classes()
        self.read_handles()
        if self.v <= 2:
            objs = self.data
        else:
            objs = self.section("AcDb:AcDbObjects")[0]
            if objs is None:
                raise DwgError("damaged DWG: object data missing")
        self.objs = objs
        dr = Drawing()
        dr.source_format = "DWG"
        dr.version = self.tag
        dr.release = VERSIONS[self.tag]
        dr.codepage = self.enc
        self.dr = dr
        self.failed = {}
        self.skipped = {}
        seen = set()
        for handle in sorted(self.hmap):
            off = self.hmap[handle]
            if off in seen:   # a crafted handle map can point many handles at one slow object
                continue
            seen.add(off)
            try:
                self.read_object(handle, off)
            except (DwgError, IndexError, struct.error, ValueError, OverflowError) as e:
                self.failed[handle] = str(e)
        dr.notes.extend(self.notes)
        dr.skipped = self.skipped
        dr.read_errors = len(self.failed)
        if self.failed:
            dr.notes.append("%d of %d objects could not be decoded and were left out" %
                            (len(self.failed), len(self.hmap)))
        self.read_preview()
        self.read_template()
        self.read_header()
        dr.finish()
        return dr

    def read_header(self):
        """Only INSUNITS is needed (drawing units for printing to scale)."""
        try:
            buf, start = self.section("AcDb:Header")
            if not buf:
                return
            r = self.bits(buf, (start + 16) * 8)
            r.rl()
            if (self.v >= 5 and getattr(self, "maint", 0) > 3) or self.v >= 7:
                r.rl()
            txt = refs = r
            if self.v >= 4:
                init = r.pos
                last = init + r.rl() - 1
                txt = self.bits(buf, 0)
                set_by_flag(txt, last)
                refs = self.bits(buf, last + 1)

            def T():
                return tv(txt, self)

            def H():
                return refs.h(0)

            def C():
                r.bs()
                if self.v >= 3:
                    r.bl()
                    flag = r.rc()
                    if flag & 1:
                        T()
                    if flag & 2:
                        T()
            u = _header_insunits(r, self.v, H, T, C)
            if u is not None and 0 <= u <= 24:
                self.dr.insunits = u
        except (DwgError, IndexError, struct.error, ValueError, OverflowError):
            pass

    def read_template(self):
        try:
            buf, s = self.section("AcDb:Template")
            if not buf:
                return
            n = struct.unpack_from("<h", buf, s)[0] * (2 if self.v >= 4 else 1)
            m = struct.unpack_from("<h", buf, s + 2 + max(n, 0))[0]
            self.dr.measurement = "metric" if m == 1 else "imperial"
        except (struct.error, IndexError):
            pass

    def read_preview(self):
        try:
            d = self.data
            a = self.preview_addr
            if self.v >= 3:
                a = a  # address points at the image page + 0x20 already
            if a <= 0 or a + 16 > len(d):
                return
            if d[a:a + 16] != bytes([0x1F, 0x25, 0x6D, 0x07, 0xD4, 0x36, 0x28, 0x28, 0x9D, 0x57, 0xCA, 0x3F,
                                     0x9D, 0x44, 0x10, 0x2B]):
                return
            p = a + 16 + 4
            n = d[p]
            p += 1
            for _ in range(n):
                code = d[p]
                start, size = struct.unpack_from("<ii", d, p + 1)
                p += 9
                if code == 6:
                    self.dr.preview = ("png", bytes(d[start:start + size]))
                elif code == 2 and not self.dr.preview:
                    self.dr.preview = ("bmp", bytes(d[start:start + size]))
        except (struct.error, IndexError):
            pass

    def read_object(self, handle, off):
        buf = self.objs
        if off < 0 or off >= len(buf):
            raise DwgError("object offset outside the file")
        r = self.bits(buf, off * 8)
        size = r.ms()
        if size <= 0:
            return
        hsize = 0
        if self.v >= 5:
            hsize = r.mc()
        start = r.pos
        o = Obj(self, buf, start, size, hsize)
        typ = o.dat.ot()
        dxfname = None
        if typ >= 500:
            cls = self.classes.get(typ)
            if not cls:
                self.skipped["custom object %d" % typ] = self.skipped.get("custom object %d" % typ, 0) + 1
                return
            dxfname = cls[0]
            fn = CLASS_READERS.get(dxfname)
            if fn is None:
                if cls[1]:
                    self.skipped[dxfname] = self.skipped.get(dxfname, 0) + 1
                return
            fn(self, o)
            return
        fn = READERS.get(typ)
        if fn is None:
            if typ in ENTITY_TYPES:
                name = TNAME.get(typ, str(typ))
                self.skipped[name] = self.skipped.get(name, 0) + 1
            return
        fn(self, o)


def _header_insunits(d, v, H, T, C):
    """INSUNITS from the AcDb:Header section. Field order follows ACadSharp's DwgHeaderReader (MIT)."""
    if v >= 6:
        d.bll()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    T()
    T()
    T()
    T()
    d.bl()
    d.bl()
    if v <= 1:
        d.bs()
    if v < 3:
        H()
    d.b()
    d.b()
    if v <= 1:
        d.b()
    d.b()
    d.b()
    d.b()
    d.b()
    d.b()
    d.b()
    d.b()
    if v <= 1:
        d.b()
    if v >= 3:
        d.b()
    d.b()
    d.b()
    d.b()
    d.b()
    if v <= 1:
        d.b()
        d.b()
    d.b()
    d.b()
    if v <= 1:
        d.b()
    d.b()
    d.b()
    d.b()
    if v <= 1:
        d.b()
    d.b()
    d.b()
    d.bs()
    if v <= 1:
        d.bs()
    d.bs()
    d.bs()
    d.bs()
    if True:
        pass
    d.bs()
    d.bs()
    if True:
        pass
    if v <= 1:
        d.bs()
    d.bs()
    if v <= 1:
        d.bs()
    d.bs()
    if v <= 1:
        d.bs()
    if v >= 3:
        d.bl()
        d.bl()
        d.bl()
    d.bs()
    d.bs()
    d.bs()
    d.bs()
    d.bs()
    d.bs()
    d.bs()
    d.bs()
    d.bs()
    d.bs()
    d.bs()
    d.bs()
    d.bs()
    d.bs()
    d.bs()
    d.bs()
    d.bs()
    if True:
        pass
    d.bs()
    d.bs()
    if True:
        pass
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    if True:
        pass
    d.bd()
    d.bd()
    T()
    d.bl()
    d.bl()
    d.bl()
    d.bl()
    if v >= 3:
        d.bl()
        d.bl()
        d.bl()
    d.bl()
    d.bl()
    d.bl()
    d.bl()
    C()
    d.h(0)
    H()
    H()
    H()
    if v >= 4:
        H()
    H()
    H()
    if v >= 2:
        d.bd()
    d.p3()
    d.p3()
    d.p3()
    d.r2()
    d.r2()
    d.bd()
    d.p3()
    d.p3()
    d.p3()
    H()
    if v >= 2:
        H()
        d.bs()
        H()
        d.p3()
        d.p3()
        d.p3()
        d.p3()
        d.p3()
        d.p3()
    d.p3()
    d.p3()
    d.p3()
    d.r2()
    d.r2()
    d.bd()
    d.p3()
    d.p3()
    d.p3()
    H()
    if v >= 2:
        H()
        d.bs()
        H()
        d.p3()
        d.p3()
        d.p3()
        d.p3()
        d.p3()
        d.p3()
        T()
        T()
    if v <= 1:
        d.b()
        d.b()
        d.b()
        d.b()
        d.b()
        d.b()
        d.b()
        d.b()
        d.b()
        d.b()
        d.b()
        d.rc()
        d.rc()
        d.b()
        d.b()
        d.rc()
        d.rc()
        d.rc()
        d.b()
        d.rc()
        d.rc()
        d.rc()
        d.rc()
        d.bs()
        d.bs()
        d.bs()
        d.bs()
        d.bs()
        d.bs()
        H()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    if v >= 4:
        d.bd()
        d.bd()
        if True:
            pass
        d.bs()
        C()
    if v >= 2:
        d.b()
        d.b()
        d.b()
        d.b()
        d.b()
        d.b()
        d.bs()
        d.bs()
        d.bs()
    if v >= 4:
        d.bs()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    if v <= 1:
        T()
        T()
        T()
        T()
        T()
    if v >= 2:
        d.bd()
        d.b()
        d.bs()
        d.b()
        d.b()
        d.b()
        d.b()
    C()
    C()
    C()
    if v >= 2:
        d.bs()
        d.bs()
        d.bs()
        d.bs()
        d.bs()
        d.bs()
        d.bs()
        d.bs()
        d.bs()
        d.bs()
        d.bs()
        d.b()
        d.b()
        d.bs()
        d.bs()
        d.bs()
        d.bs()
        d.b()
        d.bs()
    if v >= 4:
        d.b()
    if v >= 5:
        d.b()
        d.bd()
        T()
        d.bd()
        T()
    if v >= 2:
        H()
        H()
        H()
        H()
        H()
    if v >= 4:
        H()
        H()
        H()
    if v >= 2:
        d.bs()
        d.bs()
    H()
    H()
    H()
    H()
    H()
    H()
    H()
    H()
    H()
    if v <= 2:
        H()
    H()
    H()
    H()
    if v >= 2:
        d.bs()
        d.bs()
        T()
        T()
        H()
        H()
        H()
    if v >= 3:
        H()
        H()
    if v >= 4:
        H()
        if v >= 6:
            H()
    if v >= 2:
        d.bl()
        return d.bs()


def set_by_flag(r, pos):
    """Find the start of the string stream that ends at bit pos (R2007+). Returns the start bit."""
    r.pos = pos
    if not r.b():
        return -1
    length = pos - 16
    r.pos = length
    size = r.rs()
    if size & 0x8000:
        length -= 16
        r.pos = length
        hi = r.rs()
        size = (size & 0x7FFF) + ((hi & 0xFFFF) << 15)
    start = length - size
    r.pos = start
    return start


def tv(r, rd):
    n = r.bs()
    if n <= 0:
        return ""
    if rd.v >= 4:
        return r.raw(2 * n).decode("utf-16-le", "replace").replace("\0", "")
    return r.raw(n).decode(rd.enc, "replace").replace("\0", "")


class Obj:
    """One object: data, string and handle streams."""

    def __init__(self, rd, buf, start, size, hsize):
        self.rd = rd
        self.v = rd.v
        self.buf = buf
        self.start = start
        self.dat = Bits(buf, start, rd.v)
        self.hdl = Bits(buf, 0, rd.v)
        self.dat.n = self.hdl.n = min(len(buf) * 8, start + size * 8)   # a bad count can't run into later objects
        self.txt = self.dat
        self.handle = 0
        if rd.v >= 5:
            hstart = start + size * 8 - hsize
            self.hdl.pos = hstart
            t = Bits(buf, 0, rd.v)
            s = set_by_flag(t, hstart - 1)
            if s >= 0:
                self.txt = t
            else:
                self.txt = Bits(buf, len(buf) * 8, rd.v)

    def update_handles(self):
        bitsize = self.dat.rl()
        self.hdl.pos = self.start + bitsize
        if self.v == 4:
            t = Bits(self.buf, 0, self.v)
            s = set_by_flag(t, self.start + bitsize - 1)
            self.txt = t if s >= 0 else Bits(self.buf, len(self.buf) * 8, self.v)

    def tv(self):
        return tv(self.txt, self.rd)

    def h(self):
        return self.hdl.h(self.handle)

    # ------------------------------------------------ common parts
    def common(self):
        if 2 <= self.v <= 4:
            self.update_handles()
        self.handle = self.dat.h()
        size = self.dat.bs()
        while size:
            if size < 0:
                raise DwgError("bad extended data size")
            self.dat.h()
            self.dat.pos += size * 8
            size = self.dat.bs()

    def reactors(self):
        n = self.dat.bl()
        if n < 0 or n > 100000:
            raise DwgError("bad reactor count")
        for _ in range(n):
            self.h()
        if not (self.v >= 3 and self.dat.b()):
            self.h()
        if self.v >= 6:
            self.dat.b()

    def nonentity(self):
        self.common()
        if self.v <= 1:
            self.update_handles()
        self.owner = self.h()
        self.reactors()

    def entity(self, kind):
        d = self.dat
        self.common()
        if d.b():
            n = d.bll() if self.v >= 5 else d.rl()
            d.pos += n * 8
        if self.v <= 1:
            self.update_handles()
        e = Entity(kind, self.handle)
        self.entmode(e)
        return e

    def entmode(self, e):
        d = self.dat
        mode = d.bb()
        e.space = mode
        if mode == 0:
            e.owner = self.hdl.h(self.handle)
        self.reactors()
        if self.v <= 1:
            e.layer = self.h()
            if not d.b():
                e.ltype = self.h()
        if self.v < 3:
            if not d.b():
                self.h()
                self.h()
        # color
        if self.v >= 3:
            flags = d.bs()
            e.color = 0
            book = False
            if flags:
                idx = flags & 0xFFF
                f = flags & 0xFF00
                e.color = idx
                if f & 0x4000:
                    book = True
                elif f & 0x8000:
                    rgb = d.bl()
                    e.color = rgb_color(rgb, idx)
                if f & 0x2000:
                    t = d.bl()
                    if (t >> 24) & 0xFF == 2:
                        e.transparency = 1.0 - (t & 0xFF) / 255.0
            if book:
                self.h()
        else:
            e.color = d.bs()
        e.ltscale = d.bd()
        if self.v <= 1:
            e.invisible = bool(d.bs() & 1)
            return
        e.layer = self.h()
        lt = d.bb()
        e.ltflags = lt
        if lt == 3:
            e.ltype = self.h()
        if d.bb() == 3:   # plot style
            self.h()
        if self.v >= 4:
            if d.bb() == 3:   # material
                self.h()
            d.rc()            # shadow
        if self.v >= 5:
            for _ in range(3):
                if d.b():
                    self.h()
        e.invisible = bool(d.bs() & 1)
        lw = d.rc()
        e.lineweight = LINEWEIGHTS.get(lw, -1)

    def cmc(self):
        d = self.dat
        idx = d.bs()
        if self.v < 3:
            return idx
        rgb = d.bl() & 0xFFFFFFFF
        flag = d.rc()
        if flag & 1:
            self.tv()
        if flag & 2:
            self.tv()
        return rgb_color(rgb, idx)


LINEWEIGHTS = {i: w for i, w in enumerate([0, 5, 9, 13, 15, 18, 20, 25, 30, 35, 40, 50, 53, 60, 70, 80, 90, 100,
                                          106, 120, 140, 158, 200, 211])}
LINEWEIGHTS.update({28: -3, 29: -1, 30: -2, 31: -3})


def rgb_color(rgb, idx):
    rgb &= 0xFFFFFFFF
    top = rgb >> 24
    if top == 0xC0:
        return 256
    if top == 0xC1:
        return 0
    if top == 0xC3:
        return rgb & 0xFF
    if top == 0xC2 or top == 0xC8:
        return 0x1000000 | (rgb & 0xFFFFFF)
    if rgb & 0x01000000:
        return rgb & 0xFF
    if top == 0 and idx:
        return idx
    return 0x1000000 | (rgb & 0xFFFFFF)


# ------------------------------------------------------------------------------------------ object readers
def _add(rd, e):
    rd.dr.add_entity(e)
    return e


def r_line(rd, o):
    e = o.entity("LINE")
    d = o.dat
    if o.v <= 1:
        e.p1 = d.p3()
        e.p2 = d.p3()
    else:
        zflag = d.b()
        sx = d.rd()
        ex = d.dd(sx)
        sy = d.rd()
        ey = d.dd(sy)
        sz = ez = 0.0
        if not zflag:
            sz = d.rd()
            ez = d.dd(sz)
        e.p1 = (sx, sy, sz)
        e.p2 = (ex, ey, ez)
    e.thickness = d.bt()
    e.normal = d.be()
    _add(rd, e)


def r_circle(rd, o, arc=False):
    e = o.entity("ARC" if arc else "CIRCLE")
    d = o.dat
    e.center = d.p3()
    e.radius = d.bd()
    e.thickness = d.bt()
    e.normal = d.be()
    if arc:
        e.start = d.bd()
        e.end = d.bd()
    _add(rd, e)


def r_point(rd, o):
    e = o.entity("POINT")
    d = o.dat
    e.p1 = d.p3()
    e.thickness = d.bt()
    e.normal = d.be()
    d.bd()
    _add(rd, e)


def r_ellipse(rd, o):
    e = o.entity("ELLIPSE")
    d = o.dat
    e.center = d.p3()
    e.major = d.p3()
    e.normal = d.p3()
    e.ratio = max(min(d.bd(), 1.0), 1e-9)
    e.start = d.bd()
    e.end = d.bd()
    _add(rd, e)


def r_solid(rd, o, kind="SOLID"):
    e = o.entity(kind)
    d = o.dat
    e.thickness = d.bt()
    z = d.bd()
    e.pts = [d.r2() + (z,) for _ in range(4)]
    e.normal = d.be()
    _add(rd, e)


def r_face3d(rd, o):
    e = o.entity("3DFACE")
    d = o.dat
    if o.v <= 1:
        e.pts = [d.p3() for _ in range(4)]
        e.flags = d.bs()
    else:
        noflags = d.b()
        zzero = d.b()
        x, y = d.rd(), d.rd()
        z = 0.0 if zzero else d.rd()
        p1 = (x, y, z)
        p2 = (d.dd(p1[0]), d.dd(p1[1]), d.dd(p1[2]))
        p3 = (d.dd(p2[0]), d.dd(p2[1]), d.dd(p2[2]))
        p4 = (d.dd(p3[0]), d.dd(p3[1]), d.dd(p3[2]))
        e.pts = [p1, p2, p3, p4]
        e.flags = 0 if noflags else d.bs()
    _add(rd, e)


def r_lwpline(rd, o):
    e = o.entity("LWPOLYLINE")
    d = o.dat
    flags = d.bs()
    e.closed = bool(flags & 0x200)
    e.width = d.bd() if flags & 4 else 0.0
    e.elevation = d.bd() if flags & 8 else 0.0
    e.thickness = d.bd() if flags & 2 else 0.0
    e.normal = d.p3() if flags & 1 else (0.0, 0.0, 1.0)
    nv = d.bl()
    nb = d.bl() if flags & 0x10 else 0
    nids = d.bl() if flags & 0x400 else 0
    nw = d.bl() if flags & 0x20 else 0
    if nv < 0 or nv > 5_000_000:
        raise DwgError("bad vertex count")
    pts = []
    if o.v <= 1:
        for _ in range(nv):
            pts.append(d.r2())
    elif nv:
        p = d.r2()
        pts.append(p)
        for _ in range(nv - 1):
            p = (d.dd(p[0]), d.dd(p[1]))
            pts.append(p)
    bul = [d.bd() for _ in range(nb)]
    for _ in range(nids):
        d.bl()
    widths = [(d.bd(), d.bd()) for _ in range(nw)]
    e.verts = [(p[0], p[1], bul[i] if i < len(bul) else 0.0) for i, p in enumerate(pts)]
    e.widths = widths
    _add(rd, e)


def r_pline2d(rd, o):
    e = o.entity("POLYLINE")
    d = o.dat
    e.flags = d.bs()
    d.bs()
    e.width = d.bd()
    d.bd()
    e.thickness = d.bt()
    e.elevation = d.bd()
    e.normal = d.be()
    _pline_children(o, e)
    e.closed = bool(e.flags & 1)
    _add(rd, e)


def r_pline3d(rd, o, kind="POLYLINE3D"):
    e = o.entity(kind)
    d = o.dat
    if kind == "POLYLINE3D":
        d.rc()
        e.closed = bool(d.rc() & 1)
    elif kind == "PFACE":
        e.nverts = d.bs()
        e.nfaces = d.bs()
    else:  # MESH
        e.flags = d.bs()
        d.bs()
        e.m = d.bs()
        e.n = d.bs()
        d.bs()
        d.bs()
    _pline_children(o, e)
    _add(rd, e)


def _pline_children(o, e):
    d = o.dat
    owned = []
    if o.v >= 3:
        n = d.bl()
        if n < 0 or n > 5_000_000:
            raise DwgError("bad vertex count")
        owned = [o.h() for _ in range(n)]
    if o.v <= 2:
        o.h()
        o.h()
    o.h()  # seqend
    e.children = owned


def r_vertex(rd, o, kind):
    e = o.entity("VERTEX")
    d = o.dat
    e.vkind = kind
    if kind == "PFACE_FACE":
        e.face = [d.bs() for _ in range(4)]
    else:
        e.flags = d.rc()
        e.p1 = d.p3()
        if kind == "2D":
            w = d.bd()
            if w < 0:
                e.w0 = e.w1 = -w
            else:
                e.w0 = w
                e.w1 = d.bd()
            e.bulge = d.bd()
            if o.v >= 5:
                d.bl()
            d.bd()
    _add(rd, e)


def r_text(rd, o, kind="TEXT"):
    e = o.entity(kind)
    d = o.dat
    if o.v <= 1:
        elev = d.bd()
        e.p1 = d.r2() + (elev,)
        e.p2 = d.r2() + (elev,)
        e.normal = d.p3()
        e.thickness = d.bd()
        e.oblique = d.bd()
        e.rotation = d.bd()
        e.height = d.bd()
        e.wfactor = d.bd()
        e.text = o.tv()
        e.mirror = d.bs()
        e.halign = d.bs()
        e.valign = d.bs()
    else:
        f = d.rc()
        elev = 0.0 if f & 1 else d.rd()
        e.p1 = d.r2() + (elev,)
        e.p2 = None
        if not f & 2:
            e.p2 = (d.dd(e.p1[0]), d.dd(e.p1[1]), elev)
        e.normal = d.be()
        e.thickness = d.bt()
        e.oblique = 0.0 if f & 4 else d.rd()
        e.rotation = 0.0 if f & 8 else d.rd()
        e.height = d.rd()
        e.wfactor = 1.0 if f & 0x10 else d.rd()
        e.text = o.tv()
        e.mirror = 0 if f & 0x20 else d.bs()
        e.halign = 0 if f & 0x40 else d.bs()
        e.valign = 0 if f & 0x80 else d.bs()
    e.style = o.h()
    if kind in ("ATTRIB", "ATTDEF"):
        atype = 1
        if o.v >= 5:
            d.rc()
        if o.v >= 7:
            atype = d.rc()
        if atype in (2, 4):
            sub = Entity("MTEXT", 0)
            o.entmode(sub)
            _mtext_body(o, sub)
            n = d.bs()
            if n > 0:
                d.pos += n * 8
                o.h()
                d.bs()
            e.mtext = sub.text
        e.tag = o.tv()
        d.bs()
        e.flags = d.rc()
        if o.v >= 4:
            d.b()
        if kind == "ATTDEF":
            if o.v >= 5:
                d.rc()
            e.prompt = o.tv()
    _add(rd, e)


def _mtext_body(o, e):
    d = o.dat
    e.p1 = d.p3()
    e.normal = d.p3()
    e.xdir = d.p3()
    e.width = d.bd()
    if o.v >= 4:
        d.bd()
    e.height = d.bd()
    e.attach = d.bs()
    d.bs()
    d.bd()
    d.bd()
    e.text = o.tv()
    e.style = o.h()
    if o.v >= 2:
        d.bs()
        e.spacing = d.bd()
        d.b()
    if o.v >= 3:
        bg = d.bl()
        if bg & 1 or (o.v >= 7 and bg & 0x10):
            d.bd()
            o.cmc()
            d.bl()


def r_mtext(rd, o):
    e = o.entity("MTEXT")
    _mtext_body(o, e)
    _add(rd, e)


def r_insert(rd, o, minsert=False):
    e = o.entity("INSERT")
    d = o.dat
    e.p1 = d.p3()
    if o.v <= 1:
        e.scale = d.p3()
    else:
        c = d.bb()
        if c == 0:
            x = d.rd()
            e.scale = (x, d.dd(x), d.dd(x))
        elif c == 1:
            e.scale = (1.0, d.dd(1.0), d.dd(1.0))
        elif c == 2:
            x = d.rd()
            e.scale = (x, x, x)
        else:
            e.scale = (1.0, 1.0, 1.0)
    e.rotation = d.bd()
    e.normal = d.p3()
    has_atts = d.b()
    nown = 0
    if o.v >= 3 and has_atts:
        nown = d.bl()
    if minsert:
        e.cols = d.bs() & 0xFFFF
        e.rows = d.bs() & 0xFFFF
        e.colsp = d.bd()
        e.rowsp = d.bd()
    e.block = o.h()
    e.children = []
    if has_atts:
        if o.v <= 2:
            o.h()
            o.h()
        else:
            e.children = [o.h() for _ in range(nown)]
        o.h()
    _add(rd, e)


def r_block(rd, o, kind):
    e = o.entity(kind)
    if kind == "BLOCK":
        e.name = o.tv()
    _add(rd, e)


def r_seqend(rd, o):
    o.entity("SEQEND")


def r_dimension(rd, o, typ):
    e = o.entity("DIMENSION")
    d = o.dat
    e.dimkind = DIM_KIND.get(typ, "arc")
    if o.v >= 5:
        d.rc()
    e.normal = d.p3()
    mid = d.r2()
    elev = d.bd()
    e.textmid = mid + (elev,)
    d.rc()
    e.text = o.tv()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    d.bd()
    if o.v >= 2:
        d.bs()
        d.bs()
        d.bd()
        e.measurement = d.bd()
    if o.v >= 4:
        d.b()
        d.b()
        d.b()
    d.r2()
    if typ in (21, 22):
        e.p13 = d.p3()
        e.p14 = d.p3()
        e.p10 = d.p3()
        d.bd()
        if typ == 21:
            e.rotation = d.bd()
    elif typ == 23:
        e.p10, e.p13, e.p14, e.p15 = d.p3(), d.p3(), d.p3(), d.p3()
    elif typ == 24:
        d.r2()
        e.p13, e.p14, e.p15, e.p10 = d.p3(), d.p3(), d.p3(), d.p3()
    elif typ in (25, 26):
        e.p10 = d.p3()
        e.p15 = d.p3()
        d.bd()
    elif typ == 20:
        e.p10, e.p13, e.p14 = d.p3(), d.p3(), d.p3()
        d.rc()
    elif typ == "arc":
        e.p10, e.p13, e.p14, e.center = d.p3(), d.p3(), d.p3(), d.p3()
        d.b()
        d.bd()
        d.bd()
        d.b()
        d.p3()
        d.p3()
    e.dimstyle = o.h()
    e.block = o.h()
    _add(rd, e)


def r_spline(rd, o):
    e = o.entity("SPLINE")
    d = o.dat
    scen = d.bl()
    if o.v >= 6:
        flags1 = d.bl()
        knotp = d.bl()
        scen = 1 if (knotp == 15 or (flags1 & 8) == 0) else 2
    e.degree = d.bl()
    nfit = nk = nc = 0
    weighted = False
    e.closed = False
    e.fit = []
    if scen == 1:
        d.b()
        e.closed = bool(d.b())
        e.periodic = bool(d.b())
        d.bd()
        d.bd()
        nk = d.bl()
        nc = d.bl()
        weighted = d.b()
    elif scen == 2:
        d.bd()
        e.tangents = (d.p3(), d.p3())
        nfit = d.bl()
    else:
        raise DwgError("unknown spline form")
    if max(nk, nc, nfit) > 2_000_000 or min(nk, nc, nfit) < 0:
        raise DwgError("bad spline size")
    e.knots = [d.bd() for _ in range(nk)]
    ctrl, w = [], []
    for _ in range(nc):
        ctrl.append(d.p3())
        if weighted:
            w.append(d.bd())
    e.ctrl = ctrl
    e.weights = w
    e.fit = [d.p3() for _ in range(nfit)]
    _add(rd, e)


def r_hatch(rd, o):
    e = o.entity("HATCH")
    d = o.dat
    if o.v >= 3:
        grad = d.bl()
        d.bl()
        d.bd()
        d.bd()
        d.bl()
        d.bd()
        n = d.bl()
        cols = []
        for _ in range(n):
            d.bd()
            cols.append(o.cmc())
        e.gradient = bool(grad) and cols
        o.tv()
    e.elevation = d.bd()
    e.normal = d.p3()
    e.pattern = o.tv()
    e.solid = bool(d.b())
    d.b()
    npaths = d.bl()
    if npaths < 0 or npaths > 1_000_000:
        raise DwgError("bad hatch")
    paths = []
    derived = False
    for _ in range(npaths):
        flags = d.bl()
        if flags & 4:
            derived = True
        edges = []
        if not flags & 2:
            nseg = d.bl()
            for _s in range(nseg):
                t = d.rc()
                if t == 1:
                    edges.append(("line", d.r2(), d.r2()))
                elif t == 2:
                    edges.append(("arc", d.r2(), d.bd(), d.bd(), d.bd(), d.b()))
                elif t == 3:
                    edges.append(("ellipse", d.r2(), d.r2(), d.bd(), d.bd(), d.bd(), d.b()))
                elif t == 4:
                    deg = d.bl()
                    rat = d.b()
                    d.b()
                    nk = d.bl()
                    nc = d.bl()
                    knots = [d.bd() for _k in range(nk)]
                    cps, ws = [], []
                    for _c in range(nc):
                        cps.append(d.r2())
                        if rat:
                            ws.append(d.bd())
                    if o.v >= 5:
                        nf = d.bl()
                        if nf > 0:
                            for _f in range(nf):
                                d.r2()
                            d.r2()
                            d.r2()
                    edges.append(("spline", deg, knots, cps, ws))
                else:
                    raise DwgError("bad hatch edge")
            paths.append(("edges", flags, edges))
        else:
            bulges = d.b()
            closed = d.b()
            n = d.bl()
            pts = []
            for _v in range(n):
                p = d.r2()
                pts.append((p[0], p[1], d.bd() if bulges else 0.0))
            paths.append(("poly", flags, pts, closed))
        nb = d.bl()
        for _h in range(nb):
            o.h()
    e.paths = paths
    e.style = d.bs()
    d.bs()
    e.lines = []
    if not e.solid:
        e.pangle = d.bd()
        e.pscale = d.bd()
        d.b()
        nl = d.bs()
        for _ in range(nl):
            ang = d.bd()
            base = d.p2()
            offs = d.p2()
            nd = d.bs()
            dashes = [d.bd() for _k in range(nd)]
            e.lines.append((ang, base, offs, dashes))
    if derived:
        d.bd()
    _add(rd, e)


def r_leader(rd, o):
    e = o.entity("LEADER")
    d = o.dat
    d.b()
    d.bs()
    e.pathtype = d.bs()
    n = d.bl()
    if n < 0 or n > 100000:
        raise DwgError("bad leader")
    e.pts = [d.p3() for _ in range(n)]
    d.p3()  # origin
    e.normal = d.p3()
    d.p3()
    d.p3()
    if o.v >= 1:
        d.p3()
    if o.v <= 1:
        d.bd()
    if o.v <= 4:
        d.bd()
        d.bd()
    d.b()
    e.arrow = bool(d.b())
    _add(rd, e)


def r_viewport(rd, o):
    e = o.entity("VIEWPORT")
    d = o.dat
    e.center = d.p3()
    e.vw = d.bd()
    e.vh = d.bd()
    if o.v >= 2:
        e.target = d.p3()
        e.direction = d.p3()
        e.twist = d.bd()
        e.viewheight = d.bd()
        d.bd()
        d.bd()
        d.bd()
        d.bd()
        e.viewcenter = d.r2()
        d.r2()
        d.r2()
        d.r2()
        d.bs()
    if o.v >= 4:
        d.bs()
    nfrozen = 0
    if o.v >= 2:
        nfrozen = d.bl()
        e.status = d.bl()
        o.tv()
        d.rc()
        d.b()
        d.b()
        d.p3()
        d.p3()
        d.p3()
        d.bd()
        d.bs()
    if o.v >= 3:
        d.bs()
    if o.v >= 4:
        d.b()
        d.rc()
        d.bd()
        d.bd()
        o.cmc()
    if o.v <= 1:
        o.h()
    e.frozen = []
    if o.v >= 2:
        e.frozen = [o.h() for _ in range(max(0, min(nfrozen, 100000)))]
        e.clip = o.h()
    _add(rd, e)


# ---- table objects
def r_layer(rd, o):
    o.nonentity()
    d = o.dat
    lay = Layer(o.handle)
    lay.name = o.tv()
    _xref_bits(o)
    if o.v <= 1:
        lay.frozen = bool(d.b())
        lay.on = not d.b()
        d.b()
        lay.locked = bool(d.b())
    else:
        f = d.bs()
        lay.frozen = bool(f & 1)
        lay.on = not (f & 2)
        lay.locked = bool(f & 8)
        lay.plot = bool(f & 16)
        lay.lineweight = LINEWEIGHTS.get((f & 0x3E0) >> 5, -3)
    c = o.cmc()
    if c < 0x1000000 and c < 0:
        lay.on = False
        c = -c
    if c in (0, 256) or (c < 0x1000000 and c > 257):
        c = 7
    lay.color = c
    o.h()
    if o.v >= 2:
        o.h()
    if o.v >= 4:
        o.h()
    lay.ltype = o.h()
    rd.dr.layers[o.handle] = lay


def _xref_bits(o):
    d = o.dat
    if o.v >= 4:
        d.bs()
    else:
        d.b()
        d.bs()
        d.b()


def r_style(rd, o):
    o.nonentity()
    d = o.dat
    st = TextStyle(o.handle)
    st.name = o.tv()
    _xref_bits(o)
    st.shape = bool(d.b())
    d.b()
    st.height = d.bd()
    st.width = d.bd()
    st.oblique = d.bd()
    d.rc()
    d.bd()
    st.font = o.tv()
    st.bigfont = o.tv()
    rd.dr.styles[o.handle] = st


def r_ltype(rd, o):
    o.nonentity()
    d = o.dat
    lt = LineType(o.handle)
    lt.name = o.tv()
    _xref_bits(o)
    lt.desc = o.tv()
    lt.length = d.bd()
    d.rc()
    n = d.rc()
    dashes = []
    for _ in range(n):
        ln = d.bd()
        d.bs()
        d.rd()
        d.rd()
        d.bd()
        d.bd()
        d.bs()
        dashes.append(ln)
    lt.dashes = dashes
    rd.dr.ltypes[o.handle] = lt


def r_block_header(rd, o):
    o.nonentity()
    d = o.dat
    b = Block(o.handle)
    b.name = o.tv()
    _xref_bits(o)
    b.anonymous = bool(d.b())
    d.b()
    b.xref = bool(d.b())
    b.overlay = bool(d.b())
    if o.v >= 2:
        d.b()
    nown = 0
    if o.v >= 3 and not (b.xref or b.overlay):
        nown = d.bl()
        if nown < 0 or nown > 50_000_000:
            raise DwgError("bad block")
    b.base = d.p3()
    b.xref_path = o.tv()
    ninserts = 0
    if o.v >= 2:
        while d.rc() != 0:
            ninserts += 1
        b.description = o.tv()
        n = d.bl()
        if n > 0:
            d.pos += n * 8
    if o.v >= 4:
        b.units = d.bs()
        d.b()
        d.rc()
    o.h()
    b.begin = o.h()
    if o.v <= 2 and not (b.xref or b.overlay):
        b.first = o.h()
        b.last = o.h()
    b.owned = [o.h() for _ in range(nown)]
    o.h()
    if o.v >= 2:
        for _ in range(ninserts):
            o.h()
        b.layout = o.h()
    rd.dr.blocks[o.handle] = b


def r_layout(rd, o):
    o.nonentity()
    d = o.dat
    lay = Layout(o.handle)
    lay.page = o.tv()
    o.tv()
    lay.plotflags = d.bs()
    lay.margins = (d.bd(), d.bd(), d.bd(), d.bd())
    lay.paper_w = d.bd()
    lay.paper_h = d.bd()
    lay.paper_name = o.tv()
    lay.plot_origin = (d.bd(), d.bd())
    lay.paper_units = d.bs()
    lay.rotation = d.bs()
    lay.plot_type = d.bs()
    lay.window = (d.bd(), d.bd(), d.bd(), d.bd())
    if o.v <= 2:
        o.tv()
    lay.scale_num = d.bd()
    lay.scale_den = d.bd()
    o.tv()
    d.bs()
    d.bd()
    d.p2()
    if o.v >= 3:
        d.bs()
        d.bs()
        d.bs()
        o.h()
    if o.v >= 4:
        o.h()
    lay.name = o.tv()
    lay.tab = d.bl()
    d.bs()
    d.p3()
    lay.limmin = d.r2()
    lay.limmax = d.r2()
    d.p3()
    d.p3()
    d.p3()
    d.bd()
    d.bs()
    lay.extmin = d.p3()
    lay.extmax = d.p3()
    nvp = 0
    if o.v >= 3:
        nvp = d.bl()
    lay.block = o.h()
    rd.dr.layouts[o.handle] = lay


def r_block_control(rd, o):
    o.nonentity()
    n = o.dat.bl()
    for _ in range(max(0, min(n, 10_000_000))):
        o.h()
    rd.dr.model_space = o.h()
    rd.dr.paper_space = o.h()


def r_mline(rd, o):
    e = o.entity("MLINE")
    d = o.dat
    e.scale = d.bd()
    d.rc()
    e.p1 = d.p3()
    e.normal = d.p3()
    e.closed = d.bs() == 3
    nlines = d.rc()
    nverts = d.bs()
    if nverts > 1_000_000:
        raise DwgError("bad vertex count")
    e.verts = []
    for _ in range(nverts):
        pos = d.p3()
        d.p3()
        miter = d.p3()
        offs = []
        for _j in range(nlines):
            n = d.bs()
            pars = [d.bd() for _k in range(n)]
            n = d.bs()
            for _k in range(n):
                d.bd()
            offs.append(pars)
        e.verts.append((pos, miter, offs))
    _add(rd, e)


def r_wipeout(rd, o, kind="WIPEOUT"):
    e = o.entity(kind)
    d = o.dat
    d.bl()
    e.p1 = d.p3()
    e.u = d.p3()
    e.v = d.p3()
    e.size = d.r2()
    e.flags = d.bs()
    e.clipping = d.b()
    d.rc()
    d.rc()
    d.rc()
    if o.v >= 5:
        d.b()
    ct = d.bs()
    e.clip = []
    if ct == 1:
        e.clip = [d.r2(), d.r2()]
    elif ct == 2:
        n = d.bl()
        if n > 1_000_000:
            raise DwgError("bad vertex count")
        e.clip = [d.r2() for _ in range(n)]
    _add(rd, e)


def r_mleader(rd, o):
    """MULTILEADER (R2007+): leader lines, landing, and its MTEXT or block content."""
    e = o.entity("MULTILEADER")
    d = o.dat
    if o.v >= 5:
        d.bs()
    e.roots = []
    nroots = d.bl()
    if not 0 <= nroots < 10000:
        raise DwgError("bad leader count")
    for _ in range(nroots):
        d.b()
        d.b()
        conn = d.p3()
        direc = d.p3()
        for _k in range(_cnt(d.bl())):
            d.p3()
            d.p3()
        d.bl()
        landing = d.bd()
        lines = []
        for _l in range(_cnt(d.bl())):
            pts = [d.p3() for _p in range(_cnt(d.bl()))]
            for _b in range(_cnt(d.bl())):
                d.bl()
                for _q in range(_cnt(d.bl())):
                    d.p3()
                    d.p3()
            d.bl()
            if o.v >= 5:
                d.bs()
                o.cmc()
                o.h()
                d.bl()
                d.bd()
                o.h()
                d.bl()
            lines.append(pts)
        if o.v >= 5:
            d.bs()
        e.roots.append((conn, direc, landing, lines))
    e.scale_factor = d.bd()
    d.p3()
    e.text_h = d.bd()
    e.arrow = d.bd()
    d.bd()
    d.bs()
    d.bs()
    d.bs()
    d.bs()
    e.text = ""
    e.block = None
    if d.b():
        e.text = o.tv()
        d.p3()
        o.h()
        e.text_loc = d.p3()
        e.text_dir = d.p3()
        e.text_rot = d.bd()
        e.text_w = d.bd()
        d.bd()
        e.text_spacing = d.bd()
        d.bs()
        o.cmc()
        e.text_attach = d.bs()
    elif d.b():
        e.block = o.h()
        d.p3()
        e.block_loc = d.p3()
        e.block_scale = d.p3()
        e.block_rot = d.bd()
        o.cmc()
        e.block_m = [d.bd() for _ in range(16)]
    try:
        if e.text:
            d.bs()
            o.cmc()
            d.bd()
            d.bl()
            d.b()
            d.b()
            d.bs()
            d.b()
            d.bd()
            d.bd()
            d.b()
            for _ in range(_cnt(d.bl())):
                d.bd()
            d.b()
            d.b()
        d.p3()
        d.p3()
        d.p3()
        d.b()
        if o.v >= 5:
            d.bs()
            d.bs()
        o.h()
        d.bl()
        e.path_type = d.bs()
        e.line_color = o.cmc()
        o.h()
        d.bl()
        e.landing_on = d.b()
        e.dogleg = d.b()
        d.bd()
        o.h()
        e.arrow_style = d.bd()
        e.content_type = d.bs()
    except (DwgError, IndexError):
        e.line_color = 256
        e.dogleg = True
    _add(rd, e)


def _cnt(n):
    if not 0 <= n < 1_000_000:
        raise DwgError("bad count")
    return n


def r_skip_entity(rd, o, name):
    rd.skipped[name] = rd.skipped.get(name, 0) + 1


READERS = {
    T["LINE"]: r_line,
    T["CIRCLE"]: lambda rd, o: r_circle(rd, o, False),
    T["ARC"]: lambda rd, o: r_circle(rd, o, True),
    T["POINT"]: r_point,
    T["ELLIPSE"]: r_ellipse,
    T["SOLID"]: r_solid,
    T["TRACE"]: lambda rd, o: r_solid(rd, o, "TRACE"),
    T["FACE3D"]: r_face3d,
    T["LWPOLYLINE"]: r_lwpline,
    T["POLYLINE_2D"]: r_pline2d,
    T["POLYLINE_3D"]: r_pline3d,
    T["POLYLINE_PFACE"]: lambda rd, o: r_pline3d(rd, o, "PFACE"),
    T["POLYLINE_MESH"]: lambda rd, o: r_pline3d(rd, o, "MESH"),
    T["VERTEX_2D"]: lambda rd, o: r_vertex(rd, o, "2D"),
    T["VERTEX_3D"]: lambda rd, o: r_vertex(rd, o, "3D"),
    T["VERTEX_MESH"]: lambda rd, o: r_vertex(rd, o, "3D"),
    T["VERTEX_PFACE"]: lambda rd, o: r_vertex(rd, o, "3D"),
    T["VERTEX_PFACE_FACE"]: lambda rd, o: r_vertex(rd, o, "PFACE_FACE"),
    T["TEXT"]: r_text,
    T["ATTRIB"]: lambda rd, o: r_text(rd, o, "ATTRIB"),
    T["ATTDEF"]: lambda rd, o: r_text(rd, o, "ATTDEF"),
    T["MTEXT"]: r_mtext,
    T["INSERT"]: r_insert,
    T["MINSERT"]: lambda rd, o: r_insert(rd, o, True),
    T["BLOCK"]: lambda rd, o: r_block(rd, o, "BLOCK"),
    T["ENDBLK"]: lambda rd, o: r_block(rd, o, "ENDBLK"),
    T["SEQEND"]: r_seqend,
    T["SPLINE"]: r_spline,
    T["HATCH"]: r_hatch,
    T["LEADER"]: r_leader,
    T["VIEWPORT"]: r_viewport,
    T["LAYER"]: r_layer,
    T["STYLE"]: r_style,
    T["LTYPE"]: r_ltype,
    T["BLOCK_HEADER"]: r_block_header,
    T["BLOCK_CONTROL"]: r_block_control,
    T["LAYOUT"]: r_layout,
    T["MLINE"]: r_mline,
}
for _t in DIM_TYPES:
    READERS[_t] = (lambda tt: (lambda rd, o: r_dimension(rd, o, tt)))(_t)

CLASS_READERS = {
    "LWPOLYLINE": r_lwpline,
    "HATCH": r_hatch,
    "LAYOUT": r_layout,
    "ARC_DIMENSION": lambda rd, o: r_dimension(rd, o, "arc"),
    "ACIDBLOCKREFERENCE": r_insert,
    "ACAD_TABLE": r_insert,
    "MULTILEADER": r_mleader,
    "WIPEOUT": r_wipeout,
    "IMAGE": lambda rd, o: r_wipeout(rd, o, "IMAGE"),
}


def read_dwg(data, name="drawing.dwg"):
    return DwgReader(data, name).read()
