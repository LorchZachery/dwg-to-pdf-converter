"""Page setup shared by the writers: paper sizes and fitting a scene onto a page."""
import math
import re

from scene import extents

MM = 72.0 / 25.4
PAPERS = {  # width x height in mm, portrait
    "a0": (841, 1189), "a1": (594, 841), "a2": (420, 594), "a3": (297, 420), "a4": (210, 297), "a5": (148, 210),
    "letter": (215.9, 279.4), "legal": (215.9, 355.6), "tabloid": (279.4, 431.8), "ledger": (279.4, 431.8),
    "ansi-a": (215.9, 279.4), "ansi-b": (279.4, 431.8), "ansi-c": (431.8, 558.8), "ansi-d": (558.8, 863.6),
    "ansi-e": (863.6, 1117.6), "arch-a": (228.6, 304.8), "arch-b": (304.8, 457.2), "arch-c": (457.2, 609.6),
    "arch-d": (609.6, 914.4), "arch-e": (914.4, 1219.2), "arch-e1": (762, 1066.8),
}


def parse_paper(spec):
    """'a3', 'letter', 'arch-d', '420x297mm', '11x17in', 'auto', 'fit'. Returns (w, h) mm or a keyword."""
    s = (spec or "auto").strip().lower()
    if s in ("auto", "fit", "layout"):
        return s
    if s in PAPERS:
        return PAPERS[s]
    m = re.fullmatch(r"([\d.]+)\s*[x×]\s*([\d.]+)\s*(mm|in|cm)?", s)
    if m:
        w, h = float(m.group(1)), float(m.group(2))
        f = {"in": 25.4, "cm": 10.0}.get(m.group(3) or "mm", 1.0)
        if w > 0 and h > 0:
            return (w * f, h * f)
    raise ValueError("unknown paper size %r (try a4, a3, letter, tabloid, arch-d, 420x297mm or 11x17in)" % spec)


class Page:
    """A scene placed on paper. to_page maps drawing (x, y) to page millimetres with y down."""

    def __init__(self, scene, w_mm, h_mm, box, k, ox, oy, far=0, scale_note=""):
        self.scene = scene
        self.w = w_mm
        self.h = h_mm
        self.box = box
        self.k = k        # mm per drawing unit
        self.ox = ox
        self.oy = oy
        self.far = far
        self.scale_note = scale_note

    def xy(self, x, y):
        return (self.ox + (x - self.box[0]) * self.k, self.oy + (self.box[3] - y) * self.k)


def layout_page(scene, paper="auto", orientation="auto", margin_mm=10.0, metric=True, window=None,
                trim=True, scale=None, units_mm=None):
    """Fit the scene on a page. Returns a Page, or None for an empty drawing."""
    far = 0
    if window:
        box = window
    elif scene.frame and paper in ("auto", "layout"):
        box = scene.frame
    else:
        box, far = extents(scene.prims, trim=trim)
        if box is None:
            return None
    x0, y0, x1, y1 = box
    bw, bh = max(x1 - x0, 1e-9), max(y1 - y0, 1e-9)
    if bw <= 1e-9 and bh <= 1e-9:
        bw = bh = 1.0
    psize = paper
    if paper in ("auto", "layout"):
        if scene.page_mm and not window:
            psize = scene.page_mm
            margin_mm = 0.0
        else:
            psize = PAPERS["a4"] if metric else PAPERS["letter"]
    if psize == "fit":
        k = 1.0
        if scale and units_mm:
            k = units_mm / scale
        else:
            longest = max(bw, bh)
            k = 400.0 / longest
        w, h = bw * k + 2 * margin_mm, bh * k + 2 * margin_mm
        return Page(scene, w, h, (x0, y0, x1, y1), k, margin_mm, margin_mm, far)
    pw, ph = psize
    land = bw > bh
    if orientation == "portrait":
        land = False
    elif orientation == "landscape":
        land = True
    if scene.page_mm and paper in ("auto", "layout") and not window:
        land = pw > ph
    if land != (pw > ph):
        pw, ph = ph, pw
    aw, ah = pw - 2 * margin_mm, ph - 2 * margin_mm
    k = min(aw / bw, ah / bh)
    note = ""
    if scale and units_mm:
        want = units_mm / scale
        if want * bw > aw * 1.001 or want * bh > ah * 1.001:
            note = "the drawing does not fit on this paper at 1:%g; it was shrunk to fit" % scale
        else:
            k = want
            if (bw * k) * (bh * k) < 0.02 * aw * ah:
                note = ("at 1:%g the drawing fills less than 2%% of this paper; check the units "
                        "(--units) or use a smaller paper or scale" % scale)
    ox = margin_mm + (aw - bw * k) / 2
    oy = margin_mm + (ah - bh * k) / 2
    return Page(scene, pw, ph, (x0, y0, x1, y1), k, ox, oy, far, note)


def dash_mm(dash, k, min_total=0.6):
    """CAD dash list (drawing units; + dash, - gap, 0 dot) -> alternating on/off list in mm, or None."""
    if not dash:
        return None
    vals = []
    for d in dash:
        v = abs(d) * k
        on = d >= 0
        if d == 0:
            v = 0.15
        if vals and vals[-1][1] == on:
            vals[-1] = (vals[-1][0] + v, on)
        else:
            vals.append((v, on))
    if not vals:
        return None
    if not vals[0][1]:
        vals = vals[1:] + vals[:1]
        if len(vals) > 1 and vals[-1][1] == vals[0][1]:
            pass
    if len(vals) % 2:
        if len(vals) == 1:
            return None
        first = vals[0]
        last = vals[-1]
        if first[1] == last[1]:
            vals = [(first[0] + last[0], first[1])] + vals[1:-1]
    total = sum(v for v, _ in vals)
    if total < min_total or len(vals) < 2:
        return None
    return [max(v, 0.01) for v, _ in vals]


def text_width_em(s):
    """Approximate width of s in em (Helvetica metrics)."""
    w = 0
    for ch in s:
        o = ord(ch)
        w += _W[o - 32] if 32 <= o <= 126 else 556
    return w / 1000.0


_W = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278] + [556] * 10 + \
     [278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722,
      778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500,
      556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500,
      500, 500, 334, 260, 334, 584]

CAP = 0.718   # Helvetica cap height in em: CAD text height is the capital-letter height


def text_anchor(x, y, h, rot, text, hal, val, wf):
    """Return (font_size, baseline-left x, y) in the same units as h, for text drawn with Helvetica."""
    size = h / CAP
    width = text_width_em(text) * size * wf
    dx = -width * (0.0, 0.5, 1.0)[hal if hal in (0, 1, 2) else 0]
    dy = {0: 0.0, 1: 0.21 * size, 2: -h / 2.0, 3: -h}.get(val, 0.0)
    c, s = math.cos(rot), math.sin(rot)
    return size, x + dx * c - dy * s, y + dx * s + dy * c
