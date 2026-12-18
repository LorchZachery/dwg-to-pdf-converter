"""Read DXF drawing files (ASCII and binary, R12 to R2018+) into the shared cadmodel (standard library only)."""
import math
import struct

from cadmodel import Drawing, Layer, Block, Layout, TextStyle, LineType, Entity

ACADVER = {"AC1009": "R11/R12", "AC1012": "R13", "AC1014": "R14", "AC1015": "R2000", "AC1018": "R2004",
           "AC1021": "R2007", "AC1024": "R2010", "AC1027": "R2013", "AC1032": "R2018", "AC1006": "R10"}
BINARY_SENTINEL = b"AutoCAD Binary DXF\r\n\x1a\x00"
D2R = math.pi / 180.0


class DxfError(Exception):
    pass


def _dec(b):
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode("cp1252", "replace")


def _code_type(code):
    if 310 <= code <= 319 or code == 1004:
        return "b"
    if 0 <= code <= 9 or code in (100, 102, 105, 999) or 300 <= code <= 369 or 390 <= code <= 399 or \
            410 <= code <= 419 or 430 <= code <= 439 or 470 <= code <= 481 or 1000 <= code <= 1009:
        return "s"
    if 310 <= code <= 319 or code == 1004:
        return "b"
    if 10 <= code <= 59 or 110 <= code <= 149 or 210 <= code <= 239 or 460 <= code <= 469 or \
            1010 <= code <= 1059:
        return "f"
    if 60 <= code <= 79 or 170 <= code <= 179 or 270 <= code <= 289 or 370 <= code <= 389 or \
            400 <= code <= 409 or 1060 <= code <= 1070:
        return "h"   # 16-bit
    if 90 <= code <= 99 or 420 <= code <= 429 or 440 <= code <= 459 or code == 1071:
        return "l"   # 32-bit
    if 160 <= code <= 169:
        return "q"
    if 290 <= code <= 299:
        return "c"   # bool byte
    return "s"


def _tags_binary(data):
    i = len(BINARY_SENTINEL)
    n = len(data)
    # R12 binary DXF uses 1-byte group codes; R13+ uses 2-byte codes. Detect from the first tag (0, "SECTION").
    two = data[i:i + 2] == b"\0\0" and data[i + 2:i + 9] == b"SECTION"
    out = []
    while i < n:
        if two:
            code = struct.unpack_from("<H", data, i)[0]
            i += 2
        else:
            code = data[i]
            i += 1
            if code == 255:
                code = struct.unpack_from("<H", data, i)[0]
                i += 2
        t = _code_type(code)
        if t == "s":
            j = data.index(b"\0", i)
            val = data[i:j]
            i = j + 1
        elif t == "b":
            ln = data[i]
            val = data[i + 1:i + 1 + ln]
            i += 1 + ln
        elif t == "f":
            val = struct.unpack_from("<d", data, i)[0]
            i += 8
        elif t == "h":
            val = struct.unpack_from("<h", data, i)[0]
            i += 2
        elif t == "l":
            val = struct.unpack_from("<i", data, i)[0]
            i += 4
        elif t == "q":
            val = struct.unpack_from("<q", data, i)[0]
            i += 8
        else:
            val = data[i]
            i += 1
        out.append((code, val))
        if code == 0 and val == b"EOF":
            break
    return out


def _tags_ascii(text):
    lines = text.splitlines()
    out = []
    n = len(lines) - 1
    i = 0
    while i < n:
        c = lines[i].strip()
        try:
            code = int(c)
        except ValueError:
            if not c:
                i += 1
                continue
            raise DxfError("damaged DXF: line %d should be a group code, found %r" % (i + 1, c[:30]))
        val = lines[i + 1]
        if code in (1, 3) and "^" in val:
            val = val.replace("^J", "\n").replace("^I", "\t").replace("^ ", "^")
        out.append((code, val))
        i += 2
        if code == 0 and lines[i - 1].strip() == "EOF":
            break
    return out


def _decode_text(data):
    head = data[:20000]
    enc = "utf-8"
    k = head.find(b"$DWGCODEPAGE")
    ver = head.find(b"$ACADVER")
    newer = False
    if ver >= 0:
        seg = head[ver:ver + 40]
        for v in (b"AC1021", b"AC1024", b"AC1027", b"AC1032"):
            if v in seg:
                newer = True
    if not newer:
        enc = "cp1252"
        if k >= 0:
            seg = head[k:k + 60].split(b"\n")
            if len(seg) >= 4:
                cp = seg[3].strip().decode("latin-1").upper()
                if cp.startswith("ANSI_"):
                    enc = "cp" + cp[5:]
                elif cp == "DOS932":
                    enc = "cp932"
    if data[:3] == b"\xef\xbb\xbf":
        data = data[3:]
        enc = "utf-8"
    try:
        return data.decode(enc), enc
    except (UnicodeDecodeError, LookupError):
        return data.decode("cp1252", "replace"), "cp1252"


def _hex(v):
    try:
        return int(str(v).strip(), 16)
    except ValueError:
        return None


class _Ent:
    """Collects the group codes of one object."""
    __slots__ = ("type", "tags")

    def __init__(self, typ):
        self.type = typ
        self.tags = []

    def get(self, code, default=None):
        for c, v in self.tags:
            if c == code:
                return v
        return default

    def all(self, code):
        return [v for c, v in self.tags if c == code]


class DxfReader:
    def __init__(self, data, name="drawing.dxf"):
        self.name = name
        if data.startswith(BINARY_SENTINEL):
            raw = _tags_binary(data)
            self.tags = [(c, _dec(v) if isinstance(v, bytes) and _code_type(c) == "s" else v)
                         for c, v in raw]
            self.enc = "binary"
        else:
            text, self.enc = _decode_text(data)
            self.tags = _tags_ascii(text)
        if not any(c == 0 and str(v).strip() == "SECTION" for c, v in self.tags[:50]):
            raise DxfError("not a DXF file (no SECTION at the start)")
        self.next_handle = 0x7FFF0000

    def _f(self, v, d=0.0):
        try:
            return float(v)
        except (TypeError, ValueError):
            return d

    def _i(self, v, d=0):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return d

    def _s(self, v):
        return "" if v is None else str(v).strip()

    def _p(self, e, base, d=(0.0, 0.0, 0.0)):
        x = e.get(base)
        if x is None:
            return d
        return (self._f(x), self._f(e.get(base + 10)), self._f(e.get(base + 20)))

    def _h(self, e):
        h = _hex(e.get(5)) if e.get(5) is not None else _hex(e.get(105))
        if h is None:
            self.next_handle += 1
            h = self.next_handle
        return h

    # ---------------------------------------------------------- sections
    def _objects(self):
        """Split into (section name, [objects])."""
        secs = {}
        cur = None
        obj = None
        name_next = False
        for c, v in self.tags:
            if c == 0:
                sv = self._s(v)
                if sv == "SECTION":
                    name_next = True
                    obj = None
                    continue
                if sv == "ENDSEC":
                    cur = None
                    obj = None
                    continue
                if sv == "EOF":
                    self.saw_eof = True
                    break
                if cur is not None:
                    obj = _Ent(sv)
                    secs.setdefault(cur, []).append(obj)
                continue
            if name_next and c == 2:
                cur = self._s(v)
                name_next = False
                secs.setdefault(cur, [])
                continue
            if obj is not None:
                obj.tags.append((c, v))
            elif cur == "HEADER":
                secs.setdefault("_HEADER_TAGS", []).append((c, v))
        return secs

    def read(self):
        self.saw_eof = False
        secs = self._objects()
        dr = Drawing()
        dr.source_format = "DXF"
        self.dr = dr
        if not self.saw_eof:
            dr.notes.append("the DXF file ends early (no end-of-file marker); it may be cut off, so parts can be "
                            "missing")
        hdr = {}
        key = None
        for c, v in secs.get("_HEADER_TAGS", []):
            if c == 9:
                key = self._s(v)
                hdr[key] = {}
            elif key:
                hdr[key][c] = v
        dr.header = hdr
        ver = self._s(hdr.get("$ACADVER", {}).get(1, "AC1009"))
        dr.version = ver
        dr.release = ACADVER.get(ver, ver)
        dr.codepage = self.enc
        dr.insunits = self._i(hdr.get("$INSUNITS", {}).get(70, 0))
        dr.ltscale = self._f(hdr.get("$LTSCALE", {}).get(40, 1.0), 1.0)
        m = hdr.get("$MEASUREMENT", {}).get(70)
        if m is not None:
            dr.measurement = "metric" if self._i(m) == 1 else "imperial"
        self.layer_by_name = {}
        self.style_by_name = {}
        self.ltype_by_name = {}
        self.block_by_name = {}
        self.record_by_handle = {}
        for t in secs.get("TABLES", []):
            self._table(t)
        for lay in self.dr.layers.values():
            lt = self.ltype_by_name.get(getattr(lay, "ltype_name", "").upper())
            lay.ltype = lt.handle if lt else None
        # BLOCKS
        cur = None
        pending = []
        for o in secs.get("BLOCKS", []):
            if o.type == "BLOCK":
                name = self._s(o.get(2))
                b = self.block_by_name.get(name.upper())
                if b is None:
                    owner = _hex(o.get(330))
                    b = self.record_by_handle.get(owner) if owner else None
                if b is None:
                    b = Block(self._h_new())
                    b.name = name
                    dr.blocks[b.handle] = b
                    self.block_by_name[name.upper()] = b
                b.name = name
                b.base = self._p(o, 10)
                b.xref_path = self._s(o.get(1))
                flags = self._i(o.get(70))
                b.anonymous = bool(flags & 1)
                b.xref = bool(flags & 4)
                cur = b
                if o.get(67) is not None and self._i(o.get(67)) == 1 and name.upper().startswith("*PAPER_SPACE"):
                    pass
                continue
            if o.type == "ENDBLK":
                cur = None
                continue
            if cur is not None:
                pending.append((o, cur))
        model = self.block_by_name.get("*MODEL_SPACE")
        paper = self.block_by_name.get("*PAPER_SPACE")
        if model is None:
            model = Block(self._h_new())
            model.name = "*Model_Space"
            dr.blocks[model.handle] = model
            self.block_by_name["*MODEL_SPACE"] = model
        if paper is None:
            paper = Block(self._h_new())
            paper.name = "*Paper_Space"
            dr.blocks[paper.handle] = paper
            self.block_by_name["*PAPER_SPACE"] = paper
        dr.model_space = model.handle
        dr.paper_space = paper.handle
        for o in secs.get("ENTITIES", []):
            tgt = paper if self._i(o.get(67)) == 1 else model
            pending.append((o, tgt))
        self._entities(pending)
        for o in secs.get("OBJECTS", []):
            if o.type == "LAYOUT":
                self._layout(o)
        dr.finish()
        return dr

    def _h_new(self):
        self.next_handle += 1
        return self.next_handle

    # ---------------------------------------------------------- tables
    def _table(self, t):
        dr = self.dr
        typ = t.type
        if typ == "LAYER":
            lay = Layer(self._h(t))
            lay.name = self._s(t.get(2)) or "0"
            col = self._i(t.get(62, 7), 7)
            lay.on = col >= 0
            col = abs(col)
            lay.color = col if 1 <= col <= 255 else 7
            tc = t.get(420)
            if tc is not None:
                lay.color = 0x1000000 | (self._i(tc) & 0xFFFFFF)
            f = self._i(t.get(70))
            lay.frozen = bool(f & 1)
            lay.locked = bool(f & 4)
            p = t.get(290)
            lay.plot = True if p is None else bool(self._i(p))
            lay.lineweight = self._i(t.get(370, -3), -3)
            lay.ltype_name = self._s(t.get(6))
            dr.layers[lay.handle] = lay
            self.layer_by_name[lay.name.upper()] = lay
        elif typ == "STYLE":
            st = TextStyle(self._h(t))
            st.name = self._s(t.get(2))
            st.font = self._s(t.get(3))
            st.bigfont = self._s(t.get(4))
            st.width = self._f(t.get(41, 1.0), 1.0)
            st.height = self._f(t.get(40, 0.0))
            st.oblique = self._f(t.get(50, 0.0)) * D2R
            st.shape = bool(self._i(t.get(70)) & 1)
            dr.styles[st.handle] = st
            self.style_by_name[st.name.upper()] = st
        elif typ == "LTYPE":
            lt = LineType(self._h(t))
            lt.name = self._s(t.get(2))
            lt.desc = self._s(t.get(3))
            lt.length = self._f(t.get(40))
            lt.dashes = [self._f(v) for v in t.all(49)]
            dr.ltypes[lt.handle] = lt
            self.ltype_by_name[lt.name.upper()] = lt
        elif typ == "BLOCK_RECORD":
            b = Block(self._h(t))
            b.name = self._s(t.get(2))
            b.layout = _hex(t.get(340))
            b.units = self._i(t.get(70))
            dr.blocks[b.handle] = b
            self.block_by_name[b.name.upper()] = b
            self.record_by_handle[b.handle] = b

    def _layout(self, o):
        lay = Layout(self._h(o))
        lay.name = self._s(o.get(1))
        lay.tab = self._i(o.get(71))
        rec = None
        for c, v in o.tags:
            if c == 330 and _hex(v) in self.dr.blocks:
                rec = _hex(v)
        lay.block = rec
        lay.paper_w = self._f(o.get(44))
        lay.paper_h = self._f(o.get(45))
        lay.paper_name = self._s(o.get(4))
        lay.paper_units = self._i(o.get(72, 1), 1)
        lay.rotation = self._i(o.get(73))
        lay.margins = (self._f(o.get(40)), self._f(o.get(41)), self._f(o.get(42)), self._f(o.get(43)))
        lay.plot_origin = (self._f(o.get(46)), self._f(o.get(47)))
        lay.scale_num = self._f(o.get(142, 1.0), 1.0)
        lay.scale_den = self._f(o.get(143, 1.0), 1.0)
        # limits and extents follow the AcDbLayout subclass marker
        sub = False
        vals = {}
        for c, v in o.tags:
            if c == 100 and self._s(v) == "AcDbLayout":
                sub = True
                continue
            if sub and c not in vals:
                vals[c] = v
        lay.limmin = (self._f(vals.get(10)), self._f(vals.get(20)))
        lay.limmax = (self._f(vals.get(11)), self._f(vals.get(21)))
        lay.extmin = (self._f(vals.get(14)), self._f(vals.get(24)), 0.0)
        lay.extmax = (self._f(vals.get(15)), self._f(vals.get(25)), 0.0)
        lay.page = self._s(o.get(1))
        if vals.get(1) is not None:          # the layout's own name; code 1 before it is the page setup name
            lay.name = self._s(vals.get(1))
        if vals.get(71) is not None:
            lay.tab = self._i(vals.get(71))
        self.dr.layouts[lay.handle] = lay

    # ---------------------------------------------------------- entities
    def _layer(self, name):
        name = name or "0"
        lay = self.layer_by_name.get(name.upper())
        if lay is None:
            lay = Layer(self._h_new())
            lay.name = name
            self.dr.layers[lay.handle] = lay
            self.layer_by_name[name.upper()] = lay
        return lay.handle

    def _common(self, o, kind, block):
        e = Entity(kind, self._h(o))
        e.space = 0
        e.owner = block.handle
        e.layer = self._layer(self._s(o.get(8)))
        lt = self._s(o.get(6))
        if lt:
            if lt.upper() == "BYBLOCK":
                e.ltflags = 1
            elif lt.upper() == "CONTINUOUS":
                e.ltflags = 2
            elif lt.upper() != "BYLAYER":
                x = self.ltype_by_name.get(lt.upper())
                e.ltflags = 3
                e.ltype = x.handle if x else None
        e.color = self._i(o.get(62, 256), 256)
        tc = o.get(420)
        if tc is not None:
            e.color = 0x1000000 | (self._i(tc) & 0xFFFFFF)
        e.lineweight = self._i(o.get(370, -1), -1)
        e.ltscale = self._f(o.get(48, 1.0), 1.0)
        e.invisible = bool(self._i(o.get(60)))
        e.normal = self._p(o, 210, (0.0, 0.0, 1.0))
        e.children = []
        return e

    def _entities(self, items):
        dr = self.dr
        parent = None
        for o, block in items:
            t = o.type
            if t in ("VERTEX", "ATTRIB") and parent is not None:
                e = self._entity(o, block)
                if e is not None:
                    parent.children.append(e)
                    dr.add_entity(e)
                    e.space = 0
                    e.owner = parent.handle
                continue
            if t == "SEQEND":
                parent = None
                continue
            e = self._entity(o, block)
            if e is None:
                continue
            dr.add_entity(e)
            if t in ("POLYLINE",) or (t == "INSERT" and self._i(o.get(66))):
                parent = e
            else:
                parent = None
        for e in dr.entities.values():
            name = getattr(e, "block_name", None)
            if name is not None:
                b = self.block_by_name.get(name.upper())
                e.block = b.handle if b else None

    def _entity(self, o, block):
        t = o.type
        f, i, s, p = self._f, self._i, self._s, self._p
        if t == "LINE":
            e = self._common(o, t, block)
            e.p1, e.p2 = p(o, 10), p(o, 11)
            e.thickness = f(o.get(39))
        elif t in ("CIRCLE", "ARC"):
            e = self._common(o, t, block)
            e.center = p(o, 10)
            e.radius = f(o.get(40))
            e.thickness = f(o.get(39))
            if t == "ARC":
                e.start = f(o.get(50)) * D2R
                e.end = f(o.get(51)) * D2R
        elif t == "POINT":
            e = self._common(o, t, block)
            e.p1 = p(o, 10)
        elif t == "ELLIPSE":
            e = self._common(o, t, block)
            e.center = p(o, 10)
            e.major = p(o, 11)
            e.ratio = f(o.get(40), 1.0)
            e.start = f(o.get(41), 0.0)
            e.end = f(o.get(42), 2 * math.pi)
        elif t in ("SOLID", "TRACE", "3DFACE"):
            e = self._common(o, t, block)
            p1, p2, p3 = p(o, 10), p(o, 11), p(o, 12)
            p4 = p(o, 13, p3)
            e.pts = [p1, p2, p3, p4]
            e.flags = i(o.get(70))
        elif t == "LWPOLYLINE":
            e = self._common(o, t, block)
            fl = i(o.get(70))
            e.closed = bool(fl & 1)
            e.width = f(o.get(43))
            e.elevation = f(o.get(38))
            verts, widths = [], []
            cur = None
            for c, v in o.tags:
                if c == 10:
                    if cur:
                        verts.append(tuple(cur[:3]))
                        widths.append(tuple(cur[3:]))
                    cur = [f(v), 0.0, 0.0, 0.0, 0.0]
                elif cur is not None:
                    if c == 20:
                        cur[1] = f(v)
                    elif c == 42:
                        cur[2] = f(v)
                    elif c == 40:
                        cur[3] = f(v)
                    elif c == 41:
                        cur[4] = f(v)
            if cur:
                verts.append(tuple(cur[:3]))
                widths.append(tuple(cur[3:]))
            e.verts = verts
            e.widths = widths if any(a or b for a, b in widths) else []
        elif t == "POLYLINE":
            fl = i(o.get(70))
            kind = "POLYLINE"
            if fl & 64:
                kind = "PFACE"
            elif fl & 16:
                kind = "MESH"
            elif fl & 8:
                kind = "POLYLINE3D"
            e = self._common(o, kind, block)
            e.flags = fl
            e.closed = bool(fl & 1)
            e.width = f(o.get(40))
            e.elevation = f(o.get(30)) if o.get(30) is not None else 0.0
            e.m = i(o.get(71))
            e.n = i(o.get(72))
        elif t == "VERTEX":
            e = self._common(o, t, block)
            fl = i(o.get(70))
            e.flags = fl
            if fl & 128 and not fl & 64:
                e.vkind = "PFACE_FACE"
                e.face = [i(o.get(71)), i(o.get(72)), i(o.get(73)), i(o.get(74))]
            else:
                e.vkind = "3D" if fl & (32 | 64 | 128) else "2D"
            e.p1 = p(o, 10)
            e.bulge = f(o.get(42))
            e.w0, e.w1 = f(o.get(40)), f(o.get(41))
        elif t in ("TEXT", "ATTRIB", "ATTDEF"):
            e = self._common(o, t, block)
            e.p1 = p(o, 10)
            e.p2 = p(o, 11) if o.get(11) is not None else None
            e.height = f(o.get(40))
            e.text = s(o.get(1)) if o.get(1) is not None else ""
            e.text = str(o.get(1, ""))
            e.rotation = f(o.get(50)) * D2R
            e.wfactor = f(o.get(41, 1.0), 1.0)
            e.oblique = f(o.get(51)) * D2R
            st = self.style_by_name.get(s(o.get(7, "STANDARD")).upper())
            e.style = st.handle if st else None
            e.mirror = i(o.get(71))
            e.halign = i(o.get(72))
            e.valign = i(o.get(74 if t != "TEXT" else 73))
            if t != "TEXT":
                e.tag = s(o.get(2))
                e.flags = i(o.get(70))
                e.prompt = s(o.get(3))
                # multi-line attribute: embedded MTEXT text follows the 101 marker
                emb = False
                parts = []
                for c, v in o.tags:
                    if c == 101:
                        emb = True
                    elif emb and c in (1, 3):
                        parts.append(str(v))
                if parts:
                    e.mtext = "".join(parts[1:] + parts[:1]) if len(parts) > 1 else parts[0]
        elif t == "MTEXT":
            e = self._common(o, t, block)
            e.p1 = p(o, 10)
            e.height = f(o.get(40))
            e.width = f(o.get(41))
            e.attach = i(o.get(71, 1), 1)
            e.text = "".join(str(v) for v in o.all(3)) + str(o.get(1, ""))
            st = self.style_by_name.get(s(o.get(7, "STANDARD")).upper())
            e.style = st.handle if st else None
            if o.get(11) is not None:
                e.xdir = p(o, 11)
            else:
                a = f(o.get(50)) * D2R
                e.xdir = (math.cos(a), math.sin(a), 0.0)
            e.spacing = f(o.get(44, 1.0), 1.0)
        elif t == "ACAD_TABLE":
            e = self._common(o, "INSERT", block)
            e.block_name = s(o.get(2))
            e.p1 = p(o, 10)
            e.scale = (1.0, 1.0, 1.0)
            e.rotation = 0.0
        elif t in ("MULTILEADER", "MLEADER"):
            e = self._common(o, "MULTILEADER", block)
            self._mleader(o, e)
        elif t == "MLINE":
            e = self._common(o, t, block)
            e.closed = bool(i(o.get(71)) & 2)
            e.scale = f(o.get(40, 1.0), 1.0)
            e.p1 = p(o, 10)
            self._mline(o, e)
        elif t in ("WIPEOUT", "IMAGE"):
            e = self._common(o, t, block)
            e.p1, e.u, e.v = p(o, 10), p(o, 11), p(o, 12)
            e.size = (f(o.get(13, 1.0), 1.0), f(o.get(23, 1.0), 1.0))
            e.clipping = bool(i(o.get(280, 1), 1))
            xs, ys = o.all(14), o.all(24)
            e.clip = [(f(xs[k]), f(ys[k])) for k in range(min(len(xs), len(ys)))]
        elif t == "INSERT":
            e = self._common(o, t, block)
            e.block_name = s(o.get(2))
            e.p1 = p(o, 10)
            e.scale = (f(o.get(41, 1.0), 1.0), f(o.get(42, 1.0), 1.0), f(o.get(43, 1.0), 1.0))
            e.rotation = f(o.get(50)) * D2R
            e.cols = max(1, i(o.get(70, 1), 1))
            e.rows = max(1, i(o.get(71, 1), 1))
            e.colsp = f(o.get(44))
            e.rowsp = f(o.get(45))
        elif t in ("DIMENSION", "ARC_DIMENSION", "LARGE_RADIAL_DIMENSION"):
            e = self._common(o, "DIMENSION", block)
            e.block_name = s(o.get(2))
            e.text = str(o.get(1, "")) if o.get(1) is not None else ""
            e.measurement = f(o.get(42))
            dt = i(o.get(70)) & 7
            e.dimkind = {0: "linear", 1: "aligned", 2: "angular", 3: "diameter", 4: "radius", 5: "angular3p",
                         6: "ordinate"}.get(dt, "linear")
            e.p10, e.p13, e.p14 = p(o, 10), p(o, 13), p(o, 14)
            e.p15 = p(o, 15)
            e.rotation = f(o.get(50)) * D2R
            e.textmid = p(o, 11)
        elif t == "SPLINE":
            e = self._common(o, t, block)
            fl = i(o.get(70))
            e.closed = bool(fl & 1)
            e.periodic = bool(fl & 2)
            e.degree = i(o.get(71, 3), 3)
            e.knots = [f(v) for v in o.all(40)]
            xs = o.all(10)
            ys = o.all(20)
            zs = o.all(30)
            e.ctrl = [(f(xs[k]), f(ys[k]), f(zs[k]) if k < len(zs) else 0.0) for k in range(min(len(xs), len(ys)))]
            e.weights = [f(v) for v in o.all(41)]
            fx, fy, fz = o.all(11), o.all(21), o.all(31)
            e.fit = [(f(fx[k]), f(fy[k]), f(fz[k]) if k < len(fz) else 0.0) for k in range(min(len(fx), len(fy)))]
        elif t == "HATCH":
            e = self._common(o, t, block)
            self._hatch(o, e)
        elif t == "LEADER":
            e = self._common(o, t, block)
            xs, ys, zs = o.all(10), o.all(20), o.all(30)
            e.pts = [(f(xs[k]), f(ys[k]), f(zs[k]) if k < len(zs) else 0.0) for k in range(min(len(xs), len(ys)))]
            e.arrow = bool(i(o.get(71, 1), 1))
            e.pathtype = i(o.get(72))
        elif t == "VIEWPORT":
            e = self._common(o, t, block)
            e.center = p(o, 10)
            e.vw = f(o.get(40))
            e.vh = f(o.get(41))
            e.vpid = i(o.get(69))
            e.viewcenter = (f(o.get(12)), f(o.get(22)))
            e.target = p(o, 17)
            e.direction = p(o, 16, (0.0, 0.0, 1.0))
            e.twist = f(o.get(51)) * D2R
            e.viewheight = f(o.get(45))
            e.status = i(o.get(90))
            e.frozen = [_hex(v) for v in o.all(331)]
            e.clip = _hex(o.get(340)) if o.get(340) is not None else None
        else:
            if t not in ("SEQEND", "ENDBLK", "BLOCK"):
                self.dr.skipped[t] = self.dr.skipped.get(t, 0) + 1
            return None
        return e

    def _mleader(self, o, e):
        f, i = self._f, self._i
        e.roots, e.text, e.block = [], "", None
        e.text_h, e.arrow, e.text_attach, e.text_w, e.path_type, e.dogleg = 2.5, 0.0, 1, 0.0, 1, True
        e.line_color = 256
        state = "ctx0"
        root = line = None
        pt = {}
        after = False
        for c, v in o.tags:
            sv = str(v).strip() if isinstance(v, str) else v
            if c == 300 and sv == "CONTEXT_DATA{":
                state = "ctx"
                continue
            if c == 302 and sv == "LEADER{":
                root = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), 0.0, []]
                e.roots.append(root)
                state = "root"
                continue
            if c == 304 and sv == "LEADER_LINE{":
                line = []
                if root is not None:
                    root[3].append(line)
                state = "line"
                continue
            if c == 305 and state == "line":
                state = "root"
                continue
            if c == 303 and state == "root":
                state = "ctx"
                continue
            if c == 301:
                after = True
                state = "after"
                continue
            if state == "ctx":
                if c == 41:
                    e.text_h = f(v)
                elif c == 140:
                    e.arrow = f(v)
                elif c == 304:
                    e.text = str(v)
                elif c in (12, 22, 13, 23, 15, 25, 16, 26):
                    pt[c] = f(v)
                elif c == 43:
                    e.text_w = f(v)
                elif c == 171:
                    e.text_attach = i(v, 1) or 1
                elif c == 46:
                    e.block_rot = f(v)
                elif c == 341:
                    e.block_ref = str(v)
            elif state == "root":
                if c == 10:
                    root[0] = (f(v), root[0][1], 0.0)
                elif c == 20:
                    root[0] = (root[0][0], f(v), 0.0)
                elif c == 11:
                    root[1] = (f(v), root[1][1], 0.0)
                elif c == 21:
                    root[1] = (root[1][0], f(v), 0.0)
                elif c == 40:
                    root[2] = f(v)
            elif state == "line":
                if c == 10:
                    line.append([f(v), 0.0, 0.0])
                elif c == 20 and line:
                    line[-1][1] = f(v)
            elif after:
                if c == 170:
                    e.path_type = i(v, 1)
                elif c == 291:
                    e.dogleg = bool(i(v, 1))
                elif c == 91:
                    e.line_color = 256
        e.text_loc = (pt.get(12, 0.0), pt.get(22, 0.0), 0.0)
        e.text_dir = (pt.get(13, 1.0), pt.get(23, 0.0), 0.0)
        e.block_loc = (pt.get(15, 0.0), pt.get(25, 0.0), 0.0)
        e.block_scale = (pt.get(16, 1.0), pt.get(26, 1.0), 1.0)
        e.block_rot = getattr(e, "block_rot", 0.0)
        e.roots = [(r[0], r[1], r[2], [[tuple(q) for q in ln] for ln in r[3]]) for r in e.roots]
        if not e.text and getattr(e, "block_ref", None):
            e.block = _hex(e.block_ref)

    def _mline(self, o, e):
        f, i = self._f, self._i
        e.verts = []
        cur = None
        line = None
        for c, v in o.tags:
            if c in (11, 21, 31, 13, 23, 33) and cur is None and c != 11:
                continue
            if c == 11:
                cur = [[f(v), 0.0, 0.0], [0.0, 0.0, 0.0], []]
                e.verts.append(cur)
            elif cur is None:
                continue
            elif c == 21:
                cur[0][1] = f(v)
            elif c == 13:
                cur[1][0] = f(v)
            elif c == 23:
                cur[1][1] = f(v)
            elif c == 74:
                line = []
                cur[2].append(line)
            elif c == 41 and line is not None:
                line.append(f(v))
        e.verts = [(tuple(a), tuple(b), offs) for a, b, offs in e.verts]

    def _hatch(self, o, e):
        f, i = self._f, self._i
        tags = o.tags
        e.pattern = self._s(o.get(2))
        e.solid = bool(i(o.get(70)))
        e.elevation = f(o.get(30))
        e.paths = []
        e.lines = []
        e.gradient = bool(i(o.get(450))) and [7]
        k = 0
        n = len(tags)
        while k < n and tags[k][0] != 91:
            k += 1
        if k >= n:
            return
        npaths = i(tags[k][1])
        k += 1

        def take(code):
            nonlocal k
            while k < n and tags[k][0] != code:
                k += 1
            if k >= n:
                raise DxfError("damaged HATCH")
            v = tags[k][1]
            k += 1
            return v

        def pt(cx):
            x = f(take(cx))
            y = f(take(cx + 10))
            return (x, y)

        try:
            for _ in range(npaths):
                flags = i(take(92))
                if flags & 2:
                    has_bulge = i(take(72))
                    closed = i(take(73))
                    nv = i(take(93))
                    pts = []
                    for _v in range(nv):
                        x, y = pt(10)
                        bul = 0.0
                        if has_bulge and k < n and tags[k][0] == 42:
                            bul = f(tags[k][1])
                            k += 1
                        pts.append((x, y, bul))
                    e.paths.append(("poly", flags, pts, closed))
                else:
                    ne = i(take(93))
                    edges = []
                    for _e in range(ne):
                        et = i(take(72))
                        if et == 1:
                            edges.append(("line", pt(10), pt(11)))
                        elif et == 2:
                            c = pt(10)
                            r = f(take(40))
                            a0 = f(take(50)) * D2R
                            a1 = f(take(51)) * D2R
                            ccw = i(take(73))
                            edges.append(("arc", c, r, a0, a1, ccw))
                        elif et == 3:
                            c = pt(10)
                            mj = pt(11)
                            ratio = f(take(40))
                            a0 = f(take(50)) * D2R
                            a1 = f(take(51)) * D2R
                            ccw = i(take(73))
                            edges.append(("ellipse", c, mj, ratio, a0, a1, ccw))
                        elif et == 4:
                            deg = i(take(94))
                            rat = i(take(73))
                            i(take(74))
                            nk = i(take(95))
                            nc = i(take(96))
                            knots = [f(take(40)) for _q in range(nk)]
                            cps, ws = [], []
                            for _q in range(nc):
                                cps.append(pt(10))
                                if rat and k < n and tags[k][0] == 42:
                                    ws.append(f(tags[k][1]))
                                    k += 1
                            edges.append(("spline", deg, knots, cps, ws))
                    e.paths.append(("edges", flags, edges))
                nb = i(take(97))
                for _b in range(nb):
                    take(330)
            if not e.solid:
                rest = tags[k:]
                ang = scale = None
                lines = []
                cur = None
                for c, v in rest:
                    if c == 52 and ang is None:
                        ang = f(v)
                    elif c == 41 and scale is None:
                        scale = f(v)
                    elif c == 53:
                        cur = [f(v) * D2R, [0.0, 0.0], [0.0, 0.0], []]
                        lines.append(cur)
                    elif cur is not None and c == 43:
                        cur[1][0] = f(v)
                    elif cur is not None and c == 44:
                        cur[1][1] = f(v)
                    elif cur is not None and c == 45:
                        cur[2][0] = f(v)
                    elif cur is not None and c == 46:
                        cur[2][1] = f(v)
                    elif cur is not None and c == 49:
                        cur[3].append(f(v))
                e.pangle = (ang or 0.0) * D2R
                e.pscale = scale or 1.0
                e.lines = [(a, tuple(b), tuple(c), d) for a, b, c, d in lines]
        except DxfError:
            self.dr.notes.append("a hatch boundary was damaged and was drawn partly")


def read_dxf(data, name="drawing.dxf"):
    return DxfReader(data, name).read()
