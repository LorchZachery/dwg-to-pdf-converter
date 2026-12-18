"""Vector PDF writer for drawing pages (standard library only). Text uses the built-in Helvetica font."""
import math
import zlib

from pages import MM, dash_mm, text_anchor

_SUBST = {"\u2300": "\u00d8", "\u2205": "\u00d8", "\u2212": "-", "\u2010": "-", "\u2013": "\u2013",
          "\u00a0": " ", "\u2009": " ", "\u202f": " "}


def _enc(s, counter):
    out = bytearray()
    for ch in s:
        ch = _SUBST.get(ch, ch)
        try:
            out += ch.encode("cp1252")
        except UnicodeEncodeError:
            counter[0] += 1
            out += b"?"
    return bytes(out)


def _lit(b):
    return b"(" + b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)") \
        .replace(b"\r", b"\\r").replace(b"\n", b"\\n") + b")"


def _n(v):
    if abs(v) < 1e-6:
        return "0"
    s = "%.3f" % v
    s = s.rstrip("0").rstrip(".")
    return s if s not in ("-0", "") else "0"


class PdfWriter:
    def __init__(self, title="", min_line_mm=0.08, background=None):
        self.pages = []
        self.title = title
        self.min_line = min_line_mm
        self.alphas = {}
        self.unprintable = [0]
        self.background = background

    def _gs(self, a):
        a = round(max(0.0, min(1.0, a)), 2)
        if a >= 0.995:
            return None
        if a not in self.alphas:
            self.alphas[a] = "GS%d" % (len(self.alphas) + 1)
        return self.alphas[a]

    def add(self, page):
        H = page.h * MM
        ops = []
        st = {"rgb_s": None, "rgb_f": None, "lw": None, "dash": None, "gs": None}
        k = page.k

        def P(x, y):
            px, py = page.xy(x, y)
            return px * MM, H - py * MM

        def setgs(a):
            g = self._gs(a)
            if g != st["gs"]:
                ops.append("/%s gs" % (g or "GS0"))
                if g is None:
                    self.alphas.setdefault(1.0, "GS0")
                st["gs"] = g

        def stroke_style(sty):
            rgb, lw_mm, dash, alpha, ww = sty
            c = "%s %s %s RG" % tuple(_n(v / 255.0) for v in rgb)
            if c != st["rgb_s"]:
                ops.append(c)
                st["rgb_s"] = c
            w = ww * k if ww else lw_mm
            w = max(w, self.min_line) * MM
            if st["lw"] != round(w, 3):
                ops.append("%s w" % _n(w))
                st["lw"] = round(w, 3)
            d = dash_mm(dash, k) if dash else None
            ds = "[%s] 0 d" % " ".join(_n(v * MM) for v in d) if d else "[] 0 d"
            if ds != st["dash"]:
                ops.append(ds)
                st["dash"] = ds
            setgs(alpha)

        def fill_style(rgb, alpha):
            c = "%s %s %s rg" % tuple(_n(v / 255.0) for v in rgb)
            if c != st["rgb_f"]:
                ops.append(c)
                st["rgb_f"] = c
            setgs(alpha)

        def emit(prims):
            for p in prims:
                t = p[0]
                if t == "L":
                    pts = p[1]
                    stroke_style(p[3])
                    x, y = P(*pts[0])
                    seg = ["%s %s m" % (_n(x), _n(y))]
                    if len(pts) == 2 and pts[0] == pts[1]:
                        seg.append("%s %s l" % (_n(x + 0.01), _n(y)))
                    for q in pts[1:]:
                        x, y = P(*q)
                        seg.append("%s %s l" % (_n(x), _n(y)))
                    seg.append("h S" if p[2] else "S")
                    ops.append(" ".join(seg))
                elif t == "F":
                    fill_style(p[2], p[3])
                    seg = []
                    for ring in p[1]:
                        x, y = P(*ring[0])
                        seg.append("%s %s m" % (_n(x), _n(y)))
                        for q in ring[1:]:
                            x, y = P(*q)
                            seg.append("%s %s l" % (_n(x), _n(y)))
                        seg.append("h")
                    seg.append("f*")
                    ops.append(" ".join(seg))
                elif t == "T":
                    _t, x, y, h, rot, text, rgb, hal, val, wf, alpha = p
                    size, bx, by = text_anchor(x, y, h, rot, text, hal, val, wf)
                    fs = size * k * MM
                    if fs < 0.3:
                        continue
                    fill_style(rgb, alpha)
                    X, Y = P(bx, by)
                    c, s = math.cos(rot), math.sin(rot)
                    ops.append("BT /F1 1 Tf %s %s %s %s %s %s Tm %s Tj ET" % (
                        _n(fs * wf * c), _n(fs * wf * s), _n(-fs * s), _n(fs * c), _n(X), _n(Y),
                        _lit(_enc(text, self.unprintable)).decode("latin-1")))
                elif t == "C":
                    x0, y0, x1, y1 = p[1]
                    ax, ay = P(x0, y1)
                    bx, by = P(x1, y0)
                    ops.append("q %s %s %s %s re W n" % (_n(min(ax, bx)), _n(min(ay, by)), _n(abs(bx - ax)),
                                                        _n(abs(by - ay))))
                    saved = dict(st)
                    emit(p[2])
                    ops.append("Q")
                    st.update(saved)

        ops.append("1 J 1 j")
        if self.background and self.background != (255, 255, 255):
            ops.append("%s %s %s rg 0 0 %s %s re f" % (tuple(_n(v / 255.0) for v in self.background) +
                                                    (_n(page.w * MM), _n(H))))
        emit(page.scene.prims)
        self.pages.append((page.w * MM, H, "\n".join(ops).encode("latin-1")))

    def bytes(self):
        objs = []

        def add(b):
            objs.append(b)
            return len(objs)

        font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        gs_ids = {}
        for a, name in sorted(self.alphas.items(), key=lambda t: t[1]):
            gs_ids[name] = add(("<< /Type /ExtGState /CA %s /ca %s >>" % (_n(a), _n(a))).encode())
        if "GS0" not in gs_ids:
            gs_ids["GS0"] = add(b"<< /Type /ExtGState /CA 1 /ca 1 >>")
        res = "<< /Font << /F1 %d 0 R >> /ExtGState << %s >> >>" % (
            font, " ".join("/%s %d 0 R" % (n, i) for n, i in gs_ids.items()))
        pages_id = len(objs) + 1 + 2 * len(self.pages)
        kids = []
        for w, h, content in self.pages:
            z = zlib.compress(content, 6)
            cid = add(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(z) + z + b"\nendstream")
            pid = add(("<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %s %s] /Resources %s /Contents %d 0 R >>" % (
                pages_id, _n(w), _n(h), res, cid)).encode())
            kids.append(pid)
        add(("<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join("%d 0 R" % k for k in kids), len(kids))).encode())
        title = _lit(_enc(self.title or "Drawing", [0])).decode("latin-1")
        info = add(("<< /Title %s /Producer (Lorch Labs dwg-to-pdf-converter) >>" % title).encode("latin-1"))
        cat = add(("<< /Type /Catalog /Pages %d 0 R >>" % pages_id).encode())
        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offs = []
        for i, b in enumerate(objs):
            offs.append(len(out))
            out += b"%d 0 obj\n" % (i + 1) + b + b"\nendobj\n"
        xref = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
        for o in offs:
            out += b"%010d 00000 n \n" % o
        out += b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
            len(objs) + 1, cat, info, xref)
        return bytes(out)
