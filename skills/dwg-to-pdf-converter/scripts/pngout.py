"""PNG writer for drawing pages: a small pure-Python rasterizer (standard library only).

Lines, fills and clip groups are drawn exactly; text uses a simple built-in stroke font, so PNG text is
readable but plainer than in PDF or SVG (lowercase letters are drawn as small capitals).
"""
import math
import struct
import unicodedata
import zlib

from pages import dash_mm

# Stroke font on a 0-4 (x) by 0-6 (y, up) grid. Each stroke is a string of "xy" digit pairs.
_FONT = {
    "A": ["002640", "1333"], "B": ["00063645443303", "3342413000"], "C": ["4536160501103041"],
    "D": ["00063645413000"], "E": ["46060040", "0333"], "F": ["460600", "0333"],
    "G": ["45361605011030414323"], "H": ["0006", "4046", "0343"], "I": ["1636", "2620", "1030"],
    "J": ["4641301001"], "K": ["0006", "4602", "1340"], "L": ["060040"], "M": ["0006234640"],
    "N": ["00064046"], "O": ["103041453616050110"], "P": ["00063645443303"],
    "Q": ["103041453616050110", "2240"], "R": ["00063645443303", "2340"],
    "S": ["453616050413334241301001"], "T": ["0646", "2620"], "U": ["060110304146"], "V": ["062046"],
    "W": ["0610233046"], "X": ["0046", "0640"], "Y": ["0623", "4623", "2320"], "Z": ["06460040"],
    "0": ["103041453616050110", "1435"], "1": ["1526", "2620", "1030"], "2": ["05163645440040"],
    "3": ["05163645443313", "334241301001"], "4": ["30360242"], "5": ["460603334241301001"],
    "6": ["4536160501103041423303"], "7": ["064610"], "8": ["13040516364544331302011030414233"],
    "9": ["0110304145361605041343"],
    "-": ["1333"], "+": ["1333", "2224"], ".": ["2020"], ",": ["2110"], ":": ["2121", "2424"],
    ";": ["2424", "2110"], "/": ["0046"], "\\": ["0640"], "(": ["36252130"], ")": ["16272310"],
    "[": ["362620 30"], "]": ["162630 10"], "=": ["0242", "0444"], "_": ["0040"], "'": ["2624"],
    "\"": ["1614", "3634"], "*": ["2125", "1234", "1432"], "!": ["2622", "2020"], "?": ["0516364544332322", "2020"],
    "%": ["0046", "0515", "3131"], "<": ["4103 45"], ">": ["0143 05"], "#": ["1036", "2046", "0444", "0222"],
    "&": ["400405162635340301102042"], "@": ["3222334342231030414536160501"], "$": ["453616050413334241301001", "2620"],
    "^": ["152635"], "~": ["04152435 46"], "|": ["2620"], "{": ["36252421 1221 2030"], "}": ["16272423 3223 2010"],
    "\u00b0": ["15263524 15"], "\u00b1": ["1335", "2426", "1131"], "\u00d8": ["103041453616050110", "0046"],
    "\u00df": ["00051636454433 03", "334241302010"], "\u00f8": ["103041453616050110", "0046"],
}
for _k, _v in list(_FONT.items()):
    _FONT[_k] = [s.replace(" ", "") for s in _v if s.replace(" ", "").isdigit()]


def _glyph(ch):
    if ch in _FONT:
        return _FONT[ch], 1.0
    up = ch.upper()
    if up in _FONT:
        return _FONT[up], 0.75
    base = unicodedata.normalize("NFKD", ch)[:1]
    if base and base != ch:
        return _glyph(base)
    return None, 1.0


class Canvas:
    def __init__(self, w, h, bg=(255, 255, 255)):
        self.w, self.h = w, h
        self.buf = bytearray(bytes(bg) * (w * h))
        self.clip = (0, 0, w, h)

    # ---------------------------------------------------------------------------------- pixels and spans
    def _span(self, y, x0, x1, col, a):
        cx0, cy0, cx1, cy1 = self.clip
        if y < cy0 or y >= cy1:
            return
        x0 = max(x0, cx0)
        x1 = min(x1, cx1)
        if x1 <= x0:
            return
        i0 = (y * self.w + x0) * 3
        i1 = (y * self.w + x1) * 3
        if a >= 0.995:
            self.buf[i0:i1] = col * (x1 - x0)
        else:
            b = self.buf
            r, g, bl = col
            ia = 1 - a
            for i in range(i0, i1, 3):
                b[i] = int(b[i] * ia + r * a)
                b[i + 1] = int(b[i + 1] * ia + g * a)
                b[i + 2] = int(b[i + 2] * ia + bl * a)

    def fill(self, rings, col, a=1.0):
        """Even-odd fill of polygons given as lists of (x, y) pixel coordinates."""
        edges = []
        ymin, ymax = 1e18, -1e18
        for ring in rings:
            n = len(ring)
            if n < 3:
                continue
            for i in range(n):
                x0, y0 = ring[i]
                x1, y1 = ring[(i + 1) % n]
                if y0 == y1:
                    continue
                if y0 > y1:
                    x0, y0, x1, y1 = x1, y1, x0, y0
                edges.append((y0, y1, x0, (x1 - x0) / (y1 - y0)))
                ymin = min(ymin, y0)
                ymax = max(ymax, y1)
        if not edges:
            return
        cy0, cy1 = self.clip[1], self.clip[3]
        ys = max(int(math.floor(ymin)), cy0)
        ye = min(int(math.ceil(ymax)), cy1)
        if ye <= ys:
            return
        edges.sort()
        active = []
        ei = 0
        ne = len(edges)
        col = bytes(col)
        for y in range(ys, ye):
            yc = y + 0.5
            while ei < ne and edges[ei][0] <= yc:
                active.append(edges[ei])
                ei += 1
            active = [e for e in active if e[1] > yc]
            xs = sorted(e[2] + (yc - e[0]) * e[3] for e in active if e[0] <= yc)
            for j in range(0, len(xs) - 1, 2):
                xa = int(math.ceil(xs[j] - 0.5))
                xb = int(math.ceil(xs[j + 1] - 0.5))
                if xb > xa:
                    self._span(y, xa, xb, col, a)

    def _clip_seg(self, x0, y0, x1, y1, pad):
        cx0, cy0, cx1, cy1 = self.clip
        cx0 -= pad
        cy0 -= pad
        cx1 += pad
        cy1 += pad
        dx, dy = x1 - x0, y1 - y0
        t0, t1 = 0.0, 1.0
        for p, q in ((-dx, x0 - cx0), (dx, cx1 - x0), (-dy, y0 - cy0), (dy, cy1 - y0)):
            if p == 0:
                if q < 0:
                    return None
            else:
                r = q / p
                if p < 0:
                    if r > t1:
                        return None
                    t0 = max(t0, r)
                else:
                    if r < t0:
                        return None
                    t1 = min(t1, r)
        return x0 + dx * t0, y0 + dy * t0, x0 + dx * t1, y0 + dy * t1

    def thin(self, x0, y0, x1, y1, col, a=1.0, thick=1):
        seg = self._clip_seg(x0, y0, x1, y1, 1)
        if seg is None:
            return
        x0, y0, x1, y1 = seg
        n = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
        col = bytes(col)
        cx0, cy0, cx1, cy1 = self.clip
        w = self.w
        b = self.buf
        sx = (x1 - x0) / n
        sy = (y1 - y0) / n
        steep = abs(y1 - y0) > abs(x1 - x0)
        for i in range(n + 1):
            px = int(x0 + sx * i)
            py = int(y0 + sy * i)
            for t in range(thick):
                qx, qy = (px + t, py) if steep else (px, py + t)
                if cx0 <= qx < cx1 and cy0 <= qy < cy1:
                    j = (qy * w + qx) * 3
                    if a >= 0.995:
                        b[j:j + 3] = col
                    else:
                        b[j] = int(b[j] * (1 - a) + col[0] * a)
                        b[j + 1] = int(b[j + 1] * (1 - a) + col[1] * a)
                        b[j + 2] = int(b[j + 2] * (1 - a) + col[2] * a)

    def stroke(self, pts, closed, col, width, a=1.0, dash=None):
        if closed and len(pts) > 2:
            pts = list(pts) + [pts[0]]
        segs = _dashed(pts, dash) if dash else [pts]
        for run in segs:
            if len(run) == 1:
                run = [run[0], run[0]]
            if width < 2.2:
                th = 1 if width < 1.5 else 2
                for i in range(len(run) - 1):
                    self.thin(run[i][0], run[i][1], run[i + 1][0], run[i + 1][1], col, a, th)
            else:
                r = width / 2.0
                rings = []
                for i in range(len(run) - 1):
                    (xa, ya), (xb, yb) = run[i], run[i + 1]
                    if self._clip_seg(xa, ya, xb, yb, r + 1) is None:
                        continue
                    L = math.hypot(xb - xa, yb - ya)
                    if L < 1e-9:
                        continue
                    nx, ny = -(yb - ya) / L * r, (xb - xa) / L * r
                    rings.append([(xa + nx, ya + ny), (xb + nx, yb + ny), (xb - nx, yb - ny), (xa - nx, ya - ny)])
                for ring in rings:
                    self.fill([ring], col, a)
                if width > 3:
                    m = max(6, min(24, int(r)))
                    for (x, y) in run:
                        if self.clip[0] - r <= x <= self.clip[2] + r and self.clip[1] - r <= y <= self.clip[3] + r:
                            self.fill([[(x + r * math.cos(2 * math.pi * j / m), y + r * math.sin(2 * math.pi * j / m))
                                        for j in range(m)]], col, a)

    def png(self):
        raw = bytearray()
        row = self.w * 3
        for y in range(self.h):
            raw.append(0)
            raw += self.buf[y * row:(y + 1) * row]

        def chunk(t, d):
            c = struct.pack(">I", len(d)) + t + d
            return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0)) +
                chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))


def _dashed(pts, pattern):
    """Split a polyline into dash runs; pattern is alternating on/off lengths in pixels."""
    out = []
    pi = 0
    left = pattern[0]
    on = True
    cur = [pts[0]] if on else None
    for i in range(len(pts) - 1):
        (xa, ya), (xb, yb) = pts[i], pts[i + 1]
        L = math.hypot(xb - xa, yb - ya)
        pos = 0.0
        while L - pos > left:
            pos += left
            t = pos / L
            p = (xa + (xb - xa) * t, ya + (yb - ya) * t)
            if on:
                cur.append(p)
                out.append(cur)
                cur = None
            else:
                cur = [p]
            on = not on
            pi = (pi + 1) % len(pattern)
            left = pattern[pi]
            if len(out) > 200000:
                return out
        left -= L - pos
        if on:
            cur.append((xb, yb))
    if on and cur and len(cur) > 1:
        out.append(cur)
    return out


def render(page, dpi=150, width_px=None, min_line_px=1.0, background=(255, 255, 255), max_px=40_000_000):
    """Rasterize a Page. Returns PNG bytes."""
    s = (width_px / page.w) if width_px else dpi / 25.4   # pixels per mm
    W, H = max(1, int(round(page.w * s))), max(1, int(round(page.h * s)))
    if W * H > max_px:
        f = math.sqrt(max_px / float(W * H))
        s *= f
        W, H = max(1, int(page.w * s)), max(1, int(page.h * s))
    cv = Canvas(W, H, background)
    k = page.k

    def P(x, y):
        px, py = page.xy(x, y)
        return px * s, py * s

    def emit(prims):
        for p in prims:
            t = p[0]
            if t == "L":
                rgb, lw_mm, dash, alpha, ww = p[3]
                w = max((ww * k if ww else lw_mm) * s, min_line_px)
                dm = dash_mm(dash, k) if dash else None
                cv.stroke([P(*q) for q in p[1]], p[2], rgb, w, alpha, [v * s for v in dm] if dm else None)
            elif t == "F":
                cv.fill([[P(*q) for q in ring] for ring in p[1]], p[2], p[3])
            elif t == "T":
                _text(cv, p, P, k * s)
            elif t == "C":
                x0, y0, x1, y1 = p[1]
                ax, ay = P(x0, y1)
                bx, by = P(x1, y0)
                old = cv.clip
                cv.clip = (max(old[0], int(min(ax, bx))), max(old[1], int(min(ay, by))),
                           min(old[2], int(math.ceil(max(ax, bx)))), min(old[3], int(math.ceil(max(ay, by)))))
                if cv.clip[2] > cv.clip[0] and cv.clip[3] > cv.clip[1]:
                    emit(p[2])
                cv.clip = old

    emit(page.scene.prims)
    return cv.png()


ADV = 4.4   # advance per character in grid units (cap height = 6)
GX = 0.8    # horizontal squeeze of the 0-4 grid


def text_width(text, h):
    return len(text) * ADV / 6.0 * h


def _text(cv, p, P, upx):
    _t, x, y, h, rot, text, rgb, hal, val, wf, alpha = p
    hp = h * upx
    if hp < 2.5 or not text.strip():
        return
    width = text_width(text, h) * wf
    dx = -width * (0.0, 0.5, 1.0)[hal if hal in (0, 1, 2) else 0]
    dy = {0: 0.0, 1: 0.2 * h, 2: -h / 2.0, 3: -h}.get(val, 0.0)
    c, s = math.cos(rot), math.sin(rot)
    unit = h / 6.0
    lw = max(1.0, hp / 9.0)
    for i, ch in enumerate(text):
        strokes, sc = _glyph(ch)
        if not strokes:
            continue
        ox = dx + i * ADV * unit * wf
        for st in strokes:
            pts = []
            for j in range(0, len(st) - 1, 2):
                gx = int(st[j]) * GX * sc
                gy = int(st[j + 1]) * sc
                lx = ox + gx * unit * wf
                ly = dy + gy * unit
                pts.append(P(x + lx * c - ly * s, y + lx * s + ly * c))
            if len(pts) == 1:
                pts.append(pts[0])
            cv.stroke(pts, False, rgb, lw, alpha)
