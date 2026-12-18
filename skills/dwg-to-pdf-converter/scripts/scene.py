"""Turn a cadmodel.Drawing into flat 2D drawing primitives for the PDF, SVG and PNG writers.

Primitives (all coordinates in drawing units, y up):
  ("L", pts, closed, style)          polyline; style = (rgb, width, dash, alpha, world_width)
  ("F", rings, rgb, alpha)           filled area, even-odd rule
  ("T", x, y, h, rot, text, rgb, hal, val, wf, alpha)   one line of text; hal 0/1/2 = left/center/right,
                                     val 0/1/2/3 = baseline/bottom/middle/top
  ("C", rect, prims)                 group clipped to the rectangle (x0, y0, x1, y1)
"""
import colorsys
import copy
import math
import re

DEFAULT_LW = 25  # 1/100 mm
MAX_PRIMS = 2_000_000
MAX_DEPTH = 24
MAX_WORK = 3_000_000   # entity visits per page: nested block arrays can multiply past any real drawing


# ------------------------------------------------------------------------------------------------ colors
def _aci_table():
    t = [(0, 0, 0)] * 256
    base = {1: (255, 0, 0), 2: (255, 255, 0), 3: (0, 255, 0), 4: (0, 255, 255), 5: (0, 0, 255),
            6: (255, 0, 255), 7: (255, 255, 255), 8: (128, 128, 128), 9: (192, 192, 192)}
    for k, v in base.items():
        t[k] = v
    vals = [255, 165, 127, 76, 38]
    for i in range(10, 250):
        hue = ((i // 10) - 1) * 15 / 360.0
        k = i % 10
        v = vals[k // 2] / 255.0
        s = 1.0 if k % 2 == 0 else 0.5
        r, g, b = colorsys.hsv_to_rgb(hue, s, v)
        t[i] = (int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))
    for i, g in zip(range(250, 256), (51, 80, 105, 130, 190, 255)):
        t[i] = (g, g, g)
    return t


ACI = _aci_table()


def aci_rgb(c):
    if c >= 0x1000000:
        c &= 0xFFFFFF
        return ((c >> 16) & 255, (c >> 8) & 255, c & 255)
    if 1 <= c <= 255:
        return ACI[c]
    return (255, 255, 255)


def plot_rgb(rgb, mode, background=(255, 255, 255)):
    """Adjust a drawing color for paper: white becomes black, pale colors get darker."""
    if mode == "mono":
        return (0, 0, 0)
    r, g, b = rgb
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    if mode == "gray":
        v = int(min(lum, 140) * 0.8)
        return (v, v, v)
    dark_bg = sum(background) < 384
    if dark_bg:
        if lum < 40:
            return (255 - r, 255 - g, 255 - b)
        return rgb
    if max(r, g, b) - min(r, g, b) < 40 and lum > 200:   # white and near-white grays print black
        return (0, 0, 0)
    if lum > 170:
        f = 170.0 / lum
        return (int(r * f), int(g * f), int(b * f))
    return rgb


# --------------------------------------------------------------------------------------------- transforms
IDENT = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def mul(m, n):
    """m after n: apply n first, then m."""
    a, b, c, d, e, f = m
    p, q, r, s, t, u = n
    return (a * p + c * q, b * p + d * q, a * r + c * s, b * r + d * s, a * t + c * u + e, b * t + d * u + f)


def ap(m, x, y):
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


def trans(x, y):
    return (1.0, 0.0, 0.0, 1.0, x, y)


def rot(t):
    c, s = math.cos(t), math.sin(t)
    return (c, s, -s, c, 0.0, 0.0)


def scl(x, y):
    return (x, 0.0, 0.0, y, 0.0, 0.0)


def mscale(m):
    a, b, c, d, _e, _f = m
    return math.sqrt(abs(a * d - b * c)) or 1.0


def ocs_axes(n):
    nx, ny, nz = n
    ln = math.sqrt(nx * nx + ny * ny + nz * nz)
    if ln < 1e-12:
        return None
    nx, ny, nz = nx / ln, ny / ln, nz / ln
    if abs(nz - 1.0) < 1e-9:
        return None
    if abs(nx) < 1 / 64.0 and abs(ny) < 1 / 64.0:
        ax = (nz, 0.0, -nx)          # (0,1,0) x N
    else:
        ax = (-ny, nx, 0.0)          # (0,0,1) x N
    la = math.sqrt(ax[0] ** 2 + ax[1] ** 2 + ax[2] ** 2)
    ax = (ax[0] / la, ax[1] / la, ax[2] / la)
    ay = (ny * ax[2] - nz * ax[1], nz * ax[0] - nx * ax[2], nx * ax[1] - ny * ax[0])
    return ax, ay, (nx, ny, nz)


def ocs_matrix(n, elevation=0.0):
    """2D affine taking OCS (x, y) at the given elevation to WCS (x, y)."""
    axes = ocs_axes(n or (0.0, 0.0, 1.0))
    if axes is None:
        return IDENT
    ax, ay, az = axes
    return (ax[0], ax[1], ay[0], ay[1], az[0] * elevation, az[1] * elevation)


# ----------------------------------------------------------------------------------------------- geometry
def arc_pts(cx, cy, r, a0, a1, step=math.radians(4)):
    sweep = _sweep(a1 - a0)
    n = max(2, min(1440, int(math.ceil(sweep / step))))
    return [(cx + r * math.cos(a0 + sweep * k / n), cy + r * math.sin(a0 + sweep * k / n)) for k in range(n + 1)]


def _sweep(a):
    """Angle span in (0, 2pi]. A loop adding 2pi never ends on 1e300 or inf, so use modulo (nan/inf -> ValueError)."""
    if not math.isfinite(a):
        raise ValueError("angle is not a number")
    return a % (2 * math.pi) or 2 * math.pi


def _finite(p):
    t = p[0]
    if t == "L":
        vals = [v for q in p[1] for v in q]
    elif t == "F":
        vals = [v for r in p[1] for q in r for v in q]
    elif t == "T":
        vals = p[1:5]
    else:
        return True
    return all(math.isfinite(v) for v in vals)


def bulge_pts(p0, p1, bulge):
    if abs(bulge) < 1e-12:
        return [p1]
    x0, y0 = p0
    x1, y1 = p1
    dx, dy = x1 - x0, y1 - y0
    chord = math.hypot(dx, dy)
    if chord < 1e-15:
        return [p1]
    theta = 4 * math.atan(bulge)
    r = chord / (2 * math.sin(theta / 2))
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    h = r * math.cos(theta / 2)
    nx, ny = -dy / chord, dx / chord
    cx, cy = mx + nx * h, my + ny * h
    a0 = math.atan2(y0 - cy, x0 - cx)
    n = max(2, min(720, int(abs(theta) / math.radians(4)) + 1))
    out = []
    rr = math.hypot(x0 - cx, y0 - cy)
    for k in range(1, n + 1):
        a = a0 + theta * k / n
        out.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    out[-1] = p1
    return out


def bulge_path(verts, closed):
    """verts: [(x, y, bulge)] -> list of points."""
    if not verts:
        return []
    pts = [(verts[0][0], verts[0][1])]
    n = len(verts)
    last = n if closed else n - 1
    for i in range(last):
        x0, y0, b = verts[i][0], verts[i][1], verts[i][2] if len(verts[i]) > 2 else 0.0
        x1, y1 = verts[(i + 1) % n][0], verts[(i + 1) % n][1]
        pts.extend(bulge_pts((x0, y0), (x1, y1), b))
    return pts


def nurbs(deg, knots, ctrl, weights, samples=None):
    n = len(ctrl)
    if n == 0:
        return []
    if n <= deg or not 1 <= deg <= 10:   # cost grows with degree squared; real splines are degree 2-5
        return [(p[0], p[1]) for p in ctrl]
    if len(knots) != n + deg + 1:
        inner = n - deg - 1
        knots = [0.0] * (deg + 1) + [float(k + 1) for k in range(inner)] + [float(inner + 1)] * (deg + 1)
    w = weights if len(weights) == n else [1.0] * n
    t0, t1 = knots[deg], knots[n]
    if t1 <= t0:
        return [(p[0], p[1]) for p in ctrl]
    m = samples or max(24, min(4000, 10 * n))
    out = []
    for k in range(m + 1):
        t = t0 + (t1 - t0) * k / m
        if t >= t1:
            t = t1 - 1e-12 * max(1.0, abs(t1))
        s = deg
        while s < n - 1 and knots[s + 1] <= t:
            s += 1
        d = [[ctrl[j][0] * w[j], ctrl[j][1] * w[j], w[j]] for j in range(s - deg, s + 1)]
        for r in range(1, deg + 1):
            for j in range(deg, r - 1, -1):
                i = j + s - deg
                den = knots[i + deg - r + 1] - knots[i]
                a = 0.0 if den == 0 else (t - knots[i]) / den
                d[j] = [(1 - a) * d[j - 1][q] + a * d[j][q] for q in range(3)]
        x, y, ww = d[deg]
        if ww == 0:
            ww = 1.0
        out.append((x / ww, y / ww))
    return out


def interp_fit(fit, tangents=None):
    """Cubic C2 interpolation through fit points (chord-length), with optional end derivatives."""
    pts = [(p[0], p[1]) for p in fit]
    if len(pts) < 2:
        return pts
    u = [0.0]
    for i in range(1, len(pts)):
        u.append(u[-1] + math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]))
    tot = u[-1] or 1.0
    u = [x / tot for x in u]
    n = len(pts)
    t0 = t1 = None
    if tangents:
        a, b = tangents
        if math.hypot(a[0], a[1]) > 1e-12:
            t0 = (a[0], a[1])
        if math.hypot(b[0], b[1]) > 1e-12:
            t1 = (b[0], b[1])
    out = []
    for dim in (0, 1):
        y = [p[dim] for p in pts]
        h = [u[i + 1] - u[i] or 1e-12 for i in range(n - 1)]
        # solve for second derivatives M
        A = [[0.0] * 3 for _ in range(n)]
        r = [0.0] * n
        for i in range(1, n - 1):
            A[i] = [h[i - 1], 2 * (h[i - 1] + h[i]), h[i]]
            r[i] = 6 * ((y[i + 1] - y[i]) / h[i] - (y[i] - y[i - 1]) / h[i - 1])
        if t0 is not None:
            A[0] = [0.0, 2 * h[0], h[0]]
            r[0] = 6 * ((y[1] - y[0]) / h[0] - t0[dim])
        else:
            A[0] = [0.0, 1.0, 0.0]
        if t1 is not None:
            A[-1] = [h[-1], 2 * h[-1], 0.0]
            r[-1] = 6 * (t1[dim] - (y[-1] - y[-2]) / h[-1])
        else:
            A[-1] = [0.0, 1.0, 0.0]
        # Thomas algorithm
        c = [0.0] * n
        dd = [0.0] * n
        for i in range(n):
            a_, b_, c_ = A[i]
            den = b_ - a_ * (c[i - 1] if i else 0.0)
            if abs(den) < 1e-18:
                den = 1e-18
            c[i] = c_ / den
            dd[i] = (r[i] - a_ * (dd[i - 1] if i else 0.0)) / den
        M = [0.0] * n
        M[-1] = dd[-1]
        for i in range(n - 2, -1, -1):
            M[i] = dd[i] - c[i] * M[i + 1]
        out.append((y, h, M))
    res = []
    per = max(6, min(64, 2000 // max(1, n - 1)))
    for i in range(n - 1):
        for k in range(per if i < n - 2 else per + 1):
            t = k / per
            vals = []
            for y, h, M in out:
                hi = h[i]
                x = t * hi
                a = y[i]
                b = (y[i + 1] - y[i]) / hi - hi * (2 * M[i] + M[i + 1]) / 6
                cc = M[i] / 2
                d = (M[i + 1] - M[i]) / (6 * hi)
                vals.append(a + b * x + cc * x * x + d * x * x * x)
            res.append((vals[0], vals[1]))
    return res


# ---------------------------------------------------------------------------------------------- text
_SPECIAL = {"c": "\u2300", "d": "\u00b0", "p": "\u00b1", "%": "%"}


def text_codes(s):
    """Resolve %%c, %%d, %%p, %%nnn and \\U+XXXX, and drop %%u / %%o toggles."""
    if "\\U+" in s:
        s = re.sub(r"\\U\+([0-9A-Fa-f]{4})", lambda m: chr(int(m.group(1), 16)), s)
    if "%%" not in s:
        return s

    def rep(m):
        k = m.group(1)
        if k.isdigit():
            try:
                return chr(int(k))
            except ValueError:
                return ""
        k = k.lower()
        if k in ("u", "o", "k"):
            return ""
        return _SPECIAL.get(k, "")
    return re.sub(r"%%(\d{3}|[cdpuok%])", rep, s, flags=re.I)


def mtext_plain(s):
    """Strip MTEXT formatting codes. Returns a list of paragraph strings."""
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    out = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n:
            k = s[i + 1]
            if k == "P":
                out.append("\n")
                i += 2
                continue
            if k == "~":
                out.append("\u00a0")
                i += 2
                continue
            if k in "\\{}":
                out.append(k)
                i += 2
                continue
            if k in "LlOoKkNn":
                i += 2
                continue
            if k == "U" and s[i + 2:i + 3] == "+":
                try:
                    out.append(chr(int(s[i + 3:i + 7], 16)))
                except ValueError:
                    pass
                i += 7
                continue
            if k == "M" and s[i + 2:i + 3] == "+":
                i += 8
                continue
            if k == "S":
                j = s.find(";", i)
                if j < 0:
                    j = n
                frac = s[i + 2:j]
                frac = re.sub(r"[\^#]", "/", frac)
                out.append(frac.replace("/ ", "/"))
                i = j + 1
                continue
            if k in "ACFfHQTWXp":
                j = s.find(";", i)
                if k == "X":
                    i += 2
                    out.append("\n")
                    continue
                i = (j + 1) if j >= 0 else n
                continue
            i += 2
            continue
        if ch in "{}":
            i += 1
            continue
        out.append(ch)
        i += 1
    text = text_codes("".join(out))
    return text.split("\n")


# --------------------------------------------------------------------------------------------- the builder
class Ctx:
    __slots__ = ("m", "color", "layer", "lw", "ltype", "depth", "frozen", "in_block")

    def __init__(self, m=IDENT, color=7, layer=None, lw=DEFAULT_LW, ltype=None, depth=0, frozen=frozenset(),
                 in_block=False):
        self.m = m
        self.color = color
        self.layer = layer
        self.lw = lw
        self.ltype = ltype
        self.depth = depth
        self.frozen = frozen
        self.in_block = in_block


class Scene:
    def __init__(self):
        self.prims = []
        self.notes = []
        self.counts = {}
        self.not_drawn = {}
        self.frame = None
        self.page_mm = None
        self.title = ""


class Builder:
    def __init__(self, dr, opts=None):
        self.dr = dr
        o = opts or {}
        self.colors = o.get("colors", "color")
        self.background = o.get("background", (255, 255, 255))
        self.show_layers = {x.upper() for x in o.get("layers", [])} or None
        self.hide_layers = {x.upper() for x in o.get("hide_layers", [])}
        self.include_nonplot = o.get("include_nonplot", False)
        self.lw_scale = o.get("lineweight_scale", 1.0)
        self.linetypes = o.get("linetypes", True)
        self.nprims = 0
        self.work = 0
        self.in_model = False
        self.warned = set()
        self.layer0 = dr._layer0()

    # ------------------------------------------------------------ properties
    def visible_layer(self, lay, ctx):
        if lay is None:
            return True
        if not lay.on or lay.frozen:
            return False
        if lay.handle in ctx.frozen:
            return False
        name = lay.name.upper()
        if name == "DEFPOINTS":
            return False
        if not lay.plot and not self.include_nonplot:
            return False
        if self.show_layers is not None and name not in self.show_layers:
            return False
        if name in self.hide_layers:
            return False
        return True

    def eff_layer(self, e, ctx):
        lay = self.dr.layers.get(e.layer) or self.layer0
        if ctx.layer is not None and lay is self.layer0:
            return ctx.layer
        return lay

    def style(self, e, ctx, lay):
        c = e.color
        if c == 256 or c is None:
            c = lay.color if lay else 7
        elif c == 0:
            c = ctx.color
        if c is None or c in (0, 256):
            c = 7
        rgb = plot_rgb(aci_rgb(c), self.colors, self.background)
        lw = e.lineweight
        if lw == -1:
            lw = lay.lineweight if lay else -3
        elif lw == -2:
            lw = ctx.lw
        if lw is None or lw < 0:
            lw = DEFAULT_LW
        dash = None
        if self.linetypes:
            lt = None
            if e.ltflags == 0:
                lt = self.dr.ltypes.get(lay.ltype) if lay else None
            elif e.ltflags == 1:
                lt = self.dr.ltypes.get(ctx.ltype)
            elif e.ltflags == 3:
                lt = self.dr.ltypes.get(e.ltype)
            if lt is not None and lt.dashes and any(d != 0 for d in lt.dashes):
                f = (e.ltscale or 1.0) * (self.dr.ltscale or 1.0) * mscale(ctx.m)
                dash = [d * f for d in lt.dashes]
        alpha = 1.0 - (e.transparency or 0.0)
        return (rgb, lw * self.lw_scale / 100.0, dash, alpha, 0.0)

    def colorval(self, e, ctx, lay):
        c = e.color
        if c == 256:
            c = lay.color if lay else 7
        elif c == 0:
            c = ctx.color
        return c

    def lwval(self, e, ctx, lay):
        lw = e.lineweight
        if lw == -1:
            lw = lay.lineweight if lay else -3
        elif lw == -2:
            lw = ctx.lw
        return lw if lw is not None and lw >= 0 else DEFAULT_LW

    def ltval(self, e, ctx, lay):
        if e.ltflags == 0:
            return lay.ltype if lay else None
        if e.ltflags == 1:
            return ctx.ltype
        if e.ltflags == 3:
            return e.ltype
        return None

    # ------------------------------------------------------------ output helpers
    def _over_limit(self):
        if self.nprims <= MAX_PRIMS and self.work <= MAX_WORK:
            return False
        if "limit" not in self.warned:
            self.warned.add("limit")
            self.notes.append("the drawing is very large (or repeats its blocks very many times); only part of "
                              "this page was drawn")
        return True

    def _start_page(self, in_model):
        self.nprims = self.work = 0
        self.warned.discard("limit")
        self.in_model = in_model

    def _push(self, out, p):
        if not _finite(p):   # inf/nan (e.g. a 1e300 scale) would break the PDF and stop the PNG
            self.skip("object with impossible coordinates")
            return
        self.nprims += 1
        if self._over_limit():
            return
        out.append(p)

    def line(self, out, ctx, pts, closed, st, m=None):
        m = m or ctx.m
        tp = [ap(m, x, y) for x, y in pts]
        if len(tp) >= 2:
            self._push(out, ("L", tp, closed, st))

    def count(self, kind):
        self.counts[kind] = self.counts.get(kind, 0) + 1

    def skip(self, kind):
        self.not_drawn[kind] = self.not_drawn.get(kind, 0) + 1

    # ------------------------------------------------------------ entry points
    def build_block(self, block, ctx, out):
        for e in block.entities:
            self.work += 1
            if self._over_limit():
                return
            try:
                self.entity(e, ctx, out)
            except (ValueError, ZeroDivisionError, OverflowError, TypeError, IndexError):
                self.skip(e.kind + " (bad geometry)")

    def model(self):
        sc = Scene()
        self.notes = sc.notes
        self.counts = sc.counts
        self.not_drawn = sc.not_drawn
        self._start_page(True)
        b = self.dr.model_block()
        if b is not None:
            self.build_block(b, Ctx(), sc.prims)
        return sc

    def layout(self, lay, block):
        sc = Scene()
        self.notes = sc.notes
        self.counts = sc.counts
        self.not_drawn = sc.not_drawn
        sc.title = lay.name
        self._start_page(False)
        vps = sorted([e for e in block.entities if e.kind == "VIEWPORT"], key=lambda e: e.handle)
        main = None
        for v in vps:
            if getattr(v, "vpid", None) == 1:
                main = v
        if main is None and vps:
            main = vps[0]
        self.main_vp = main
        self.build_block(block, Ctx(), sc.prims)
        # page frame from the layout's paper
        w, h = lay.paper_w, lay.paper_h
        if lay.rotation in (1, 3):
            w, h = h, w
        unit = 1.0 if lay.paper_units == 1 else (25.4 if lay.paper_units == 0 else 1.0)
        (x0, y0), (x1, y1) = lay.limmin, lay.limmax
        if w > 0 and h > 0:
            sc.page_mm = (w, h)
            if x1 > x0 and y1 > y0:
                sc.frame = (x0, y0, x1, y1)
            else:
                ox, oy = 0.0, 0.0
                sc.frame = (ox, oy, ox + w / unit, oy + h / unit)
        return sc

    # ------------------------------------------------------------ entities
    def entity(self, e, ctx, out):
        if e.invisible:
            return
        k = e.kind
        if k == "ATTDEF" and ctx.in_block:
            return
        lay = self.eff_layer(e, ctx)
        if k != "VIEWPORT" and not self.visible_layer(lay, ctx):
            return
        fn = getattr(self, "e_" + k, None)
        if fn is None:
            self.skip(k)
            return
        self.count(k)
        fn(e, ctx, out, lay)

    def e_LINE(self, e, ctx, out, lay):
        st = self.style(e, ctx, lay)
        self.line(out, ctx, [e.p1[:2], e.p2[:2]], False, st)

    def e_CIRCLE(self, e, ctx, out, lay):
        st = self.style(e, ctx, lay)
        m = mul(ctx.m, ocs_matrix(e.normal, e.center[2]))
        pts = arc_pts(e.center[0], e.center[1], abs(e.radius), 0.0, 2 * math.pi)
        self.line(out, ctx, pts[:-1], True, st, m)

    def e_ARC(self, e, ctx, out, lay):
        st = self.style(e, ctx, lay)
        m = mul(ctx.m, ocs_matrix(e.normal, e.center[2]))
        pts = arc_pts(e.center[0], e.center[1], abs(e.radius), e.start, e.end)
        self.line(out, ctx, pts, False, st, m)

    def e_ELLIPSE(self, e, ctx, out, lay):
        st = self.style(e, ctx, lay)
        cx, cy, cz = e.center
        mx, my, mz = e.major
        nx, ny, nz = e.normal or (0, 0, 1)
        # minor axis = normal x major * ratio
        vx, vy = (ny * mz - nz * my) * e.ratio, (nz * mx - nx * mz) * e.ratio
        t0, t1 = e.start, e.end
        full = abs((t1 - t0) % (2 * math.pi)) < 1e-9 or abs(t1 - t0 - 2 * math.pi) < 1e-9
        sweep = _sweep(t1 - t0)
        if full:
            sweep = 2 * math.pi
        n = max(8, min(1440, int(sweep / math.radians(3)) + 1))
        pts = [(cx + mx * math.cos(t0 + sweep * i / n) + vx * math.sin(t0 + sweep * i / n),
                cy + my * math.cos(t0 + sweep * i / n) + vy * math.sin(t0 + sweep * i / n)) for i in range(n + 1)]
        self.line(out, ctx, pts[:-1] if full else pts, full, st)

    def e_POINT(self, e, ctx, out, lay):
        st = self.style(e, ctx, lay)
        x, y = ap(ctx.m, e.p1[0], e.p1[1])
        self._push(out, ("L", [(x, y), (x, y)], False, st))

    def _solid(self, e, ctx, out, lay):
        st = self.style(e, ctx, lay)
        m = mul(ctx.m, ocs_matrix(e.normal))
        p = [ap(m, q[0], q[1]) for q in e.pts]
        ring = [p[0], p[1], p[3], p[2]] if p[2] != p[3] else [p[0], p[1], p[2]]
        self._push(out, ("F", [ring], st[0], st[3]))

    e_SOLID = _solid
    e_TRACE = _solid

    def e_MLINE(self, e, ctx, out, lay):
        st = self.style(e, ctx, lay)
        nl = max((len(v[2]) for v in e.verts), default=0)
        for j in range(nl):
            pts = []
            for pos, mit, offs in e.verts:
                d = offs[j][0] if j < len(offs) and offs[j] else 0.0
                pts.append((pos[0] + mit[0] * d, pos[1] + mit[1] * d))
            self.line(out, ctx, pts, e.closed, st)
        if nl == 0 and len(e.verts) > 1:
            self.line(out, ctx, [v[0][:2] for v in e.verts], e.closed, st)

    def _image_ring(self, e, unit):
        (ix, iy, _), (ux, uy, _), (vx, vy, _) = e.p1, e.u, e.v
        w, h = (1.0, 1.0) if unit else e.size
        clip = e.clip if getattr(e, "clipping", True) and len(e.clip) >= 2 else []
        if not clip:
            clip = [(-0.5, -0.5), (w - 0.5, h - 0.5)]
        if len(clip) == 2:
            (a, b), (c, d) = clip
            clip = [(a, b), (c, b), (c, d), (a, d)]
        ring = []
        for x, y in clip:
            fu, fv = x + 0.5, h - y - 0.5
            ring.append(ap(self._m, ix + ux * fu + vx * fv, iy + uy * fu + vy * fv))
        return ring

    def e_WIPEOUT(self, e, ctx, out, lay):
        self._m = ctx.m
        ring = self._image_ring(e, True)
        if len(ring) >= 3:
            self._push(out, ("F", [ring], self.background, 1.0))

    def e_IMAGE(self, e, ctx, out, lay):
        self._m = ctx.m
        ring = self._image_ring(e, False)
        st = self.style(e, ctx, lay)
        if len(ring) >= 3:
            self._push(out, ("L", ring, True, (st[0], st[1], None, 0.5, 0.0)))
        self.skip("IMAGE (pictures are separate files; only their outline is drawn)")

    def e_3DFACE(self, e, ctx, out, lay):
        st = self.style(e, ctx, lay)
        p = [(q[0], q[1]) for q in e.pts]
        flags = getattr(e, "flags", 0) or 0
        edges = [(0, 1), (1, 2), (2, 3), (3, 0)]
        for i, (a, b) in enumerate(edges):
            if flags & (1 << i):
                continue
            if p[a] != p[b]:
                self.line(out, ctx, [p[a], p[b]], False, st)

    def e_LWPOLYLINE(self, e, ctx, out, lay):
        st = self.style(e, ctx, lay)
        width = e.width or 0.0
        if not width and e.widths:
            ws = [a + b for a, b in e.widths]
            width = sum(ws) / (2 * len(ws)) if ws else 0.0
        if width > 0:
            st = st[:4] + (width * mscale(ctx.m),)
        m = mul(ctx.m, ocs_matrix(e.normal, e.elevation or 0.0))
        pts = bulge_path(e.verts, e.closed)
        if e.closed and len(pts) > 1 and pts[0] == pts[-1]:
            pts = pts[:-1]
        if len(pts) == 1:
            pts = pts * 2
        self.line(out, ctx, pts, e.closed, st, m)

    def e_POLYLINE(self, e, ctx, out, lay):
        st = self.style(e, ctx, lay)
        verts = [v for v in e.children if not (getattr(v, "flags", 0) & 16)]
        if (e.flags or 0) & 4:  # spline-fit: draw only the fit vertices
            fit = [v for v in verts if getattr(v, "flags", 0) & 8]
            if fit:
                verts = fit
        width = e.width or 0.0
        if not width:
            ws = [getattr(v, "w0", 0.0) or 0.0 for v in verts]
            width = sum(ws) / len(ws) if ws else 0.0
        if width > 0:
            st = st[:4] + (width * mscale(ctx.m),)
        m = mul(ctx.m, ocs_matrix(e.normal, e.elevation or 0.0))
        vv = [(v.p1[0], v.p1[1], getattr(v, "bulge", 0.0) or 0.0) for v in verts]
        pts = bulge_path(vv, e.closed)
        if e.closed and len(pts) > 1 and pts[0] == pts[-1]:
            pts = pts[:-1]
        self.line(out, ctx, pts, e.closed, st, m)

    def e_POLYLINE3D(self, e, ctx, out, lay):
        st = self.style(e, ctx, lay)
        pts = [(v.p1[0], v.p1[1]) for v in e.children if not (getattr(v, "flags", 0) & 16)]
        self.line(out, ctx, pts, e.closed, st)

    def e_PFACE(self, e, ctx, out, lay):
        st = self.style(e, ctx, lay)
        verts = [v for v in e.children if getattr(v, "vkind", "") != "PFACE_FACE"]
        faces = [v for v in e.children if getattr(v, "vkind", "") == "PFACE_FACE"]
        drawn = set()
        for f in faces:
            idx = [i for i in f.face if i]
            for j in range(len(idx)):
                a, b = idx[j], idx[(j + 1) % len(idx)]
                if a < 0:
                    continue
                a, b = abs(a), abs(b)
                key = (min(a, b), max(a, b))
                if key in drawn or a > len(verts) or b > len(verts):
                    continue
                drawn.add(key)
                pa, pb = verts[a - 1].p1, verts[b - 1].p1
                self.line(out, ctx, [pa[:2], pb[:2]], False, st)

    def e_MESH(self, e, ctx, out, lay):
        st = self.style(e, ctx, lay)
        verts = [v.p1[:2] for v in e.children]
        m, n = getattr(e, "m", 0) or 0, getattr(e, "n", 0) or 0
        if m * n != len(verts) or m < 1 or n < 1:
            self.line(out, ctx, verts, False, st)
            return
        for i in range(m):
            self.line(out, ctx, verts[i * n:(i + 1) * n], bool(e.flags & 32), st)
        for j in range(n):
            self.line(out, ctx, [verts[i * n + j] for i in range(m)], bool(e.flags & 1), st)

    def e_SPLINE(self, e, ctx, out, lay):
        st = self.style(e, ctx, lay)
        if e.ctrl:
            pts = nurbs(e.degree or 3, e.knots, e.ctrl, e.weights)
        elif e.fit:
            pts = interp_fit(e.fit, getattr(e, "tangents", None))
        else:
            return
        self.line(out, ctx, pts, False, st)

    def e_LEADER(self, e, ctx, out, lay):
        st = self.style(e, ctx, lay)
        pts = [(p[0], p[1]) for p in e.pts]
        if len(pts) < 2:
            return
        if getattr(e, "pathtype", 0) == 1 and len(pts) >= 3:
            pts = interp_fit(pts)
        self.line(out, ctx, pts, False, st)
        if getattr(e, "arrow", False):
            (x0, y0), (x1, y1) = pts[0], pts[1]
            L = math.hypot(x1 - x0, y1 - y0)
            if L > 0:
                size = min(L / 3, self._dim_arrow())
                ux, uy = (x1 - x0) / L, (y1 - y0) / L
                bx, by = x0 + ux * size, y0 + uy * size
                w = size / 6
                tri = [(x0, y0), (bx - uy * w, by + ux * w), (bx + uy * w, by - ux * w)]
                self._push(out, ("F", [[ap(ctx.m, *p) for p in tri]], st[0], st[3]))

    def e_MULTILEADER(self, e, ctx, out, lay):
        st = self.style(e, ctx, lay)
        lc = getattr(e, "line_color", 256)
        lst = st
        if lc not in (256, None):
            lst = (plot_rgb(aci_rgb(ctx.color if lc == 0 else lc), self.colors, self.background),) + st[1:]
        size = abs(getattr(e, "arrow", 0.0) or 0.0) or self._dim_arrow()
        for conn, direc, landing, lines in e.roots:
            cx, cy = conn[0], conn[1]
            for pts in lines:
                path = [(p[0], p[1]) for p in pts] + [(cx, cy)]
                if len(path) < 2:
                    continue
                if getattr(e, "path_type", 1) == 2 and len(path) >= 3:
                    path = interp_fit(path)
                self.line(out, ctx, path, False, lst)
                if getattr(e, "path_type", 1) != 0:
                    (x0, y0), (x1, y1) = path[0], path[1]
                    L = math.hypot(x1 - x0, y1 - y0)
                    if L > 0:
                        sz = min(L / 2, size)
                        ux, uy = (x1 - x0) / L, (y1 - y0) / L
                        bx, by = x0 + ux * sz, y0 + uy * sz
                        w = sz / 6
                        tri = [(x0, y0), (bx - uy * w, by + ux * w), (bx + uy * w, by - ux * w)]
                        self._push(out, ("F", [[ap(ctx.m, *p) for p in tri]], lst[0], lst[3]))
            if getattr(e, "dogleg", True) and landing:
                self.line(out, ctx, [(cx, cy), (cx + direc[0] * landing, cy + direc[1] * landing)], False, lst)
        if e.text:
            xd = getattr(e, "text_dir", None) or (1.0, 0.0, 0.0)
            rot_ = math.atan2(xd[1], xd[0])
            h = e.text_h or 2.5
            self._mtext_lines(mtext_plain(e.text), e.text_loc[0], e.text_loc[1], h, rot_,
                              getattr(e, "text_attach", 1) or 1, getattr(e, "text_w", 0.0) or 0.0, ctx, out, st,
                              IDENT, 1.0, getattr(e, "text_spacing", 1.0) or 1.0)
        elif e.block is not None:
            ins = copy.copy(e)
            ins.kind = "INSERT"
            ins.p1 = e.block_loc
            ins.scale = e.block_scale
            ins.rotation = e.block_rot
            ins.normal = (0.0, 0.0, 1.0)
            ins.children = []
            ins.cols = ins.rows = 1
            self.e_INSERT(ins, ctx, out, lay)

    def _dim_arrow(self):
        return 2.5 if self.dr.measurement == "metric" else 0.18

    # ---- text
    def _style_wf(self, e):
        st = self.dr.styles.get(getattr(e, "style", None))
        return (st.width if st and st.width else 1.0), st

    def _text_prim(self, out, ctx, x, y, h, rot_, text, rgb, hal, val, wf, alpha=1.0, m=None):
        m = m or ctx.m
        if not text.strip() or h <= 0:
            return
        X, Y = ap(m, x, y)
        a, b, c, d, _e, _f = m
        dx, dy = a * math.cos(rot_) + c * math.sin(rot_), b * math.cos(rot_) + d * math.sin(rot_)
        uy = (-math.sin(rot_), math.cos(rot_))
        hy = math.hypot(a * uy[0] + c * uy[1], b * uy[0] + d * uy[1])
        ang = math.atan2(dy, dx)
        if a * d - b * c < 0:
            # mirrored: keep text readable (AutoCAD's default MIRRTEXT = 0)
            ang = math.atan2(dy, dx) + math.pi
            if hal in (0, 2):
                hal = 2 - hal
        self._push(out, ("T", X, Y, h * hy, ang, text, rgb, hal, val, wf, alpha))

    def e_TEXT(self, e, ctx, out, lay, attrib=False):
        st = self.style(e, ctx, lay)
        text = text_codes(e.text or "")
        if e.kind == "ATTDEF" and not ctx.in_block:
            text = getattr(e, "tag", "") or text
        if getattr(e, "mtext", None):
            lines = mtext_plain(e.mtext)
            self._mtext_lines(lines, e.p1[0], e.p1[1], e.height, e.rotation, 1, 0.0, ctx, out, st,
                              ocs_matrix(e.normal, e.p1[2]), (e.wfactor or 1.0))
            return
        hal, val = e.halign or 0, e.valign or 0
        x, y = e.p1[0], e.p1[1]
        if (hal or val) and e.p2 is not None:
            x, y = e.p2[0], e.p2[1]
        wf = e.wfactor or 1.0
        rot_ = e.rotation or 0.0
        if hal in (3, 5) and e.p2 is not None:
            # aligned / fit: text spans the two points
            dx, dy = e.p2[0] - e.p1[0], e.p2[1] - e.p1[1]
            rot_ = math.atan2(dy, dx)
            x, y = (e.p1[0] + e.p2[0]) / 2, (e.p1[1] + e.p2[1]) / 2
            hal = 1
            val = 0
        elif hal == 4:
            hal, val = 1, 2
        m = mul(ctx.m, ocs_matrix(e.normal, e.p1[2] if e.p1 else 0.0))
        if (e.mirror or 0) & 2:
            m = mul(m, (-1.0, 0.0, 0.0, 1.0, 2 * x, 0.0))
        if (e.mirror or 0) & 4:
            m = mul(m, (1.0, 0.0, 0.0, -1.0, 0.0, 2 * y))
        self._text_prim(out, ctx, x, y, e.height, rot_, text, st[0], hal, val, wf, st[3], m)

    e_ATTDEF = e_TEXT

    def e_ATTRIB(self, e, ctx, out, lay):
        if (getattr(e, "flags", 0) or 0) & 1:
            return
        self.e_TEXT(e, ctx, out, lay)

    def _mtext_lines(self, paras, x, y, h, rot_, attach, width, ctx, out, st, m, wf=1.0, spacing=1.0):
        if h <= 0:
            return
        cw = 0.6 * h * wf
        lines = []
        for p in paras:
            if width and width > 0 and len(p) * cw > width * 1.02:
                words = p.split(" ")
                cur = ""
                for w in words:
                    trial = (cur + " " + w) if cur else w
                    if len(trial) * cw > width * 1.02 and cur:
                        lines.append(cur)
                        cur = w
                    else:
                        cur = trial
                lines.append(cur)
            else:
                lines.append(p)
        lh = h * 5.0 / 3.0 * (spacing or 1.0)
        n = len(lines)
        row = (attach - 1) // 3   # 0 top, 1 middle, 2 bottom
        col = (attach - 1) % 3
        total = h + (n - 1) * lh
        if row == 0:
            top = 0.0
        elif row == 1:
            top = total / 2
        else:
            top = total
        if col == 0:
            dxl, hal = 0.0, 0
        elif col == 1:
            dxl, hal = 0.0, 1
        else:
            dxl, hal = 0.0, 2
        mm = mul(m, mul(trans(x, y), rot(rot_)))
        for i, ln in enumerate(lines):
            ly = top - h - i * lh
            self._text_prim(out, ctx, dxl, ly, h, 0.0, ln, st[0], hal, 0, wf, st[3], mul(ctx.m, mm))

    def e_MTEXT(self, e, ctx, out, lay):
        st = self.style(e, ctx, lay)
        paras = mtext_plain(e.text or "")
        xd = getattr(e, "xdir", None) or (1.0, 0.0, 0.0)
        rot_ = math.atan2(xd[1], xd[0])
        h = e.height
        m = IDENT
        wf, _s = self._style_wf(e)
        self._mtext_lines(paras, e.p1[0], e.p1[1], h, rot_, e.attach or 1, e.width or 0.0, ctx, out, st, m,
                          wf, getattr(e, "spacing", 1.0) or 1.0)

    # ---- blocks
    def e_INSERT(self, e, ctx, out, lay):
        b = self.dr.blocks.get(getattr(e, "block", None))
        if b is None:
            self.skip("INSERT (block missing)")
            return
        if ctx.depth >= MAX_DEPTH:
            self.skip("INSERT (nested too deep)")
            return
        if b.xref and not b.entities:
            self.skip("external reference (xref) " + (b.xref_path or b.name))
        sx, sy, _sz = e.scale
        col = self.colorval(e, ctx, lay)
        lw = self.lwval(e, ctx, lay)
        lt = self.ltval(e, ctx, lay)
        ocs = ocs_matrix(e.normal, e.p1[2])
        cols = max(1, getattr(e, "cols", 1) or 1)
        rows = max(1, getattr(e, "rows", 1) or 1)
        if cols * rows > 100000:
            cols = rows = 1
            self.notes.append("a block array was too large and was drawn once")
        base = b.base
        for r_ in range(rows):
            for c_ in range(cols):
                m = mul(ctx.m, ocs)
                m = mul(m, trans(e.p1[0], e.p1[1]))
                m = mul(m, rot(e.rotation or 0.0))
                if cols > 1 or rows > 1:
                    m = mul(m, trans(c_ * (getattr(e, "colsp", 0.0) or 0.0), r_ * (getattr(e, "rowsp", 0.0) or 0.0)))
                m = mul(m, scl(sx or 1.0, sy or 1.0))
                m = mul(m, trans(-base[0], -base[1]))
                sub = Ctx(m, col, lay, lw, lt, ctx.depth + 1, ctx.frozen, True)
                self.build_block(b, sub, out)
        for a in e.children:
            if a.kind == "ATTRIB" and not a.invisible:
                alay = self.eff_layer(a, ctx)
                if self.visible_layer(alay, ctx):
                    self.count("ATTRIB")
                    self.e_ATTRIB(a, ctx, out, alay)

    def e_DIMENSION(self, e, ctx, out, lay):
        b = self.dr.blocks.get(getattr(e, "block", None))
        if b is not None and b.entities and ctx.depth < MAX_DEPTH:
            col = self.colorval(e, ctx, lay)
            sub = Ctx(ctx.m, col, lay, self.lwval(e, ctx, lay), self.ltval(e, ctx, lay), ctx.depth + 1,
                      ctx.frozen, True)
            self.build_block(b, sub, out)
            return
        # no picture block (QCAD, LibreCAD, generated DXF): draw a plain dimension from its points
        st = self.style(e, ctx, lay)
        kind = getattr(e, "dimkind", "linear")
        h = self._dim_arrow()
        meas = getattr(e, "measurement", None)
        p10 = getattr(e, "p10", None)
        p13, p14, p15 = getattr(e, "p13", None), getattr(e, "p14", None), getattr(e, "p15", None)
        tm = getattr(e, "textmid", None)
        rot_ = 0.0
        prefix = ""
        drew = False
        try:
            if kind in ("linear", "aligned") and p10 and p13 and p14:
                if kind == "aligned":
                    a = math.atan2(p14[1] - p13[1], p14[0] - p13[0])
                else:
                    a = getattr(e, "rotation", 0.0) or 0.0
                u = (math.cos(a), math.sin(a))
                d1 = _proj(p10, u, p13)
                d2 = _proj(p10, u, p14)
                calc = abs((p14[0] - p13[0]) * u[0] + (p14[1] - p13[1]) * u[1])
                if meas is None or meas <= 0 or not math.isfinite(meas):
                    meas = calc
                self.line(out, ctx, [p13[:2], d1], False, st)
                self.line(out, ctx, [p14[:2], d2], False, st)
                self.line(out, ctx, [d1, d2], False, st)
                self._arrow(out, ctx, d1, d2, h, st)
                self._arrow(out, ctx, d2, d1, h, st)
                rot_ = a
                if math.cos(rot_) < -1e-9 or (abs(math.cos(rot_)) < 1e-9 and math.sin(rot_) < 0):
                    rot_ += math.pi
                if not tm or (abs(tm[0]) < 1e-12 and abs(tm[1]) < 1e-12):
                    tm = ((d1[0] + d2[0]) / 2 - u[1] * h * 0.8, (d1[1] + d2[1]) / 2 + u[0] * h * 0.8, 0.0)
                drew = True
            elif kind in ("radius", "diameter") and p10 and p15:
                calc = math.hypot(p15[0] - p10[0], p15[1] - p10[1])
                if meas is None or meas <= 0 or not math.isfinite(meas):
                    meas = calc
                self.line(out, ctx, [p10[:2], p15[:2]], False, st)
                self._arrow(out, ctx, p15[:2], p10[:2], h, st)
                if kind == "diameter":
                    self._arrow(out, ctx, p10[:2], p15[:2], h, st)
                prefix = "R" if kind == "radius" else "\u00d8"
                if not tm or (abs(tm[0]) < 1e-12 and abs(tm[1]) < 1e-12):
                    tm = p15
                drew = True
        except (TypeError, IndexError, ValueError):
            drew = False
        txt = e.text or ""
        if meas is not None and meas >= 0 and math.isfinite(meas):
            val = ("%.4f" % meas).rstrip("0").rstrip(".")
            if not txt or txt.strip() == "<>":
                txt = prefix + val
            else:
                txt = txt.replace("<>", val)
        elif "<>" in txt or not txt:
            txt = txt.replace("<>", "")
        if txt.strip() and txt.strip() != "." and tm:
            self._text_prim(out, ctx, tm[0], tm[1], h, rot_, text_codes(txt), st[0], 1, 2, 1.0)
        if not drew:
            self.skip("DIMENSION (drawn as text only)")

    def _arrow(self, out, ctx, tip, tail, size, st):
        L = math.hypot(tail[0] - tip[0], tail[1] - tip[1])
        if L <= 0:
            return
        size = min(size, L / 3)
        ux, uy = (tail[0] - tip[0]) / L, (tail[1] - tip[1]) / L
        bx, by = tip[0] + ux * size, tip[1] + uy * size
        w = size / 6
        tri = [(tip[0], tip[1]), (bx - uy * w, by + ux * w), (bx + uy * w, by - ux * w)]
        self._push(out, ("F", [[ap(ctx.m, *p) for p in tri]], st[0], st[3]))

    # ---- hatch
    def _hatch_rings(self, e):
        rings = []
        for p in e.paths:
            if p[0] == "poly":
                _k, _flags, pts, closed = p
                ring = bulge_path(pts, True)
            else:
                ring = []
                for ed in p[2]:
                    t = ed[0]
                    if t == "line":
                        seg = [ed[1], ed[2]]
                    elif t == "arc":
                        _t, c, r, a0, a1, ccw = ed
                        seg = arc_pts(c[0], c[1], r, a0, a1) if ccw else _cw_arc(c, r, a0, a1)
                    elif t == "ellipse":
                        _t, c, mj, ratio, a0, a1, ccw = ed
                        seg = _ell_edge(c, mj, ratio, a0, a1, ccw)
                    else:
                        _t, deg, knots, cps, ws = ed
                        seg = nurbs(deg, knots, [(q[0], q[1], 0.0) for q in cps], ws)
                    if ring and seg and _far(ring[-1], seg[0]) and not _far(ring[-1], seg[-1]):
                        seg = list(reversed(seg))
                    ring.extend(seg)
            if len(ring) >= 3:
                rings.append(ring)
        return rings

    def e_HATCH(self, e, ctx, out, lay):
        st = self.style(e, ctx, lay)
        rings = self._hatch_rings(e)
        if not rings:
            return
        m = mul(ctx.m, ocs_matrix(e.normal, e.elevation or 0.0))
        trings = [[ap(m, x, y) for x, y in r] for r in rings]
        if e.solid or getattr(e, "gradient", None):
            rgb = st[0]
            if getattr(e, "gradient", None) and not e.solid:
                g = e.gradient[0] if isinstance(e.gradient, list) and e.gradient else 7
                rgb = plot_rgb(aci_rgb(g if isinstance(g, int) else 7), self.colors, self.background)
            self._push(out, ("F", trings, rgb, st[3] * (0.6 if getattr(e, "gradient", None) else 1.0)))
            return
        cache = self.__dict__.setdefault("_hatch_cache", {})
        if id(e) not in cache:   # a block inserted many times reuses its hatch lines (they are in OCS)
            cache[id(e)] = hatch_lines(rings, e.lines)
        segs = cache[id(e)]
        if segs is None:
            # too dense to draw line by line: a light tint keeps the area visible
            self._push(out, ("F", trings, st[0], 0.18 * st[3]))
            return
        thin = (st[0], min(st[1], 0.13), None, st[3], 0.0)
        for a, b in segs:
            self._push(out, ("L", [ap(m, *a), ap(m, *b)], False, thin))

    # ---- paper space viewports
    def _model_box(self):
        if not hasattr(self, "_mbox"):
            saved = (self.notes, self.counts, self.not_drawn, self.nprims)
            sc = Builder(self.dr, {"colors": self.colors}).model()
            self._mbox = extents(sc.prims)[0]
            self.notes, self.counts, self.not_drawn, self.nprims = saved
        return self._mbox

    def e_VIEWPORT(self, e, ctx, out, lay):
        if ctx.in_block or ctx.depth or self.in_model or e is getattr(self, "main_vp", None):
            return
        if e.vw <= 0 or e.vh <= 0:
            return
        model = self.dr.model_block()
        if model is None:
            return
        vh_, vc_ = getattr(e, "viewheight", 0), getattr(e, "viewcenter", None)
        if not vh_ or vc_ is None:
            # R13/R14 keep the view in a separate table: show the whole model instead
            box = self._model_box()
            if box is None:
                return
            bw, bh = box[2] - box[0], box[3] - box[1]
            vh_ = max(bh, bw * e.vh / e.vw, 1e-9) * 1.05
            vc_ = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
            if "oldvp" not in self.warned:
                self.warned.add("oldvp")
                self.notes.append("this older drawing doesn't store what its layout viewports show; they show the "
                                  "whole model")
        d = getattr(e, "direction", (0.0, 0.0, 1.0)) or (0.0, 0.0, 1.0)
        if abs(d[0]) > 1e-6 or abs(d[1]) > 1e-6:
            if "3dview" not in self.warned:
                self.warned.add("3dview")
                self.notes.append("a layout viewport shows a 3D view; it is drawn as a plan (top) view")
        s = e.vh / vh_
        tx, ty = (getattr(e, "target", (0, 0, 0)) or (0, 0, 0))[:2]
        vcx, vcy = vc_
        cx, cy = e.center[0], e.center[1]
        m = trans(cx, cy)
        m = mul(m, scl(s, s))
        m = mul(m, trans(-vcx, -vcy))
        m = mul(m, rot(-(getattr(e, "twist", 0.0) or 0.0)))
        m = mul(m, trans(-tx, -ty))
        frozen = frozenset(h for h in (getattr(e, "frozen", None) or []) if h)
        sub = Ctx(mul(ctx.m, m), 7, None, DEFAULT_LW, None, ctx.depth + 1, frozen, False)
        inner = []
        self.build_block(model, sub, inner)
        x0, y0 = ap(ctx.m, cx - e.vw / 2, cy - e.vh / 2)
        x1, y1 = ap(ctx.m, cx + e.vw / 2, cy + e.vh / 2)
        self._push(out, ("C", (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)), inner))


def _far(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1]) > 1e-6 * (1 + abs(a[0]) + abs(a[1]))


def _cw_arc(c, r, a0, a1):
    """Clockwise hatch arc edge: stored angles are mirrored."""
    s, e_ = -a0, -a1
    sweep = _sweep(s - e_)
    n = max(2, int(sweep / math.radians(4)) + 1)
    return [(c[0] + r * math.cos(s - sweep * k / n), c[1] + r * math.sin(s - sweep * k / n)) for k in range(n + 1)]


def _ell_edge(c, mj, ratio, a0, a1, ccw):
    mx, my = mj
    vx, vy = -my * ratio, mx * ratio
    if not ccw:
        a0, a1 = -a0, -a1
        sweep = _sweep(a0 - a1)
        sgn = -1
    else:
        sweep = _sweep(a1 - a0)
        sgn = 1
    n = max(4, int(sweep / math.radians(4)) + 1)
    out = []
    for k in range(n + 1):
        t = a0 + sgn * sweep * k / n
        out.append((c[0] + mx * math.cos(t) + vx * math.sin(t), c[1] + my * math.cos(t) + vy * math.sin(t)))
    return out


def hatch_lines(rings, pattern, max_segments=60000):
    """Clip hatch pattern line families to the boundary (even-odd). Returns [(p, q)] or None if too dense."""
    if not pattern:
        pattern = [(math.radians(45), (0.0, 0.0), (0.0, 1.0), [])]
    xs = [p[0] for r in rings for p in r]
    ys = [p[1] for r in rings for p in r]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    edges = []
    for r in rings:
        for i in range(len(r)):
            edges.append((r[i], r[(i + 1) % len(r)]))
    segs = []
    for ang, base, off, dashes in pattern:
        dx, dy = math.cos(ang), math.sin(ang)
        ox, oy = off
        # spacing perpendicular to the line direction
        perp = -ox * dy + oy * dx
        if abs(perp) < 1e-12:
            continue
        shift = ox * dx + oy * dy
        nx, ny = -dy, dx
        corners = [(x0, y0), (x1, y0), (x0, y1), (x1, y1)]
        ds = [(px - base[0]) * nx + (py - base[1]) * ny for px, py in corners]
        k0 = int(math.floor(min(ds) / perp)) if perp > 0 else int(math.floor(max(ds) / perp))
        k1 = int(math.ceil(max(ds) / perp)) if perp > 0 else int(math.ceil(min(ds) / perp))
        if k0 > k1:
            k0, k1 = k1, k0
        if (k1 - k0) * max(1, len(dashes)) > max_segments or (k1 - k0) * len(edges) > 20 * max_segments * 100:
            return None
        if dashes and all(d < 0 for d in dashes):
            continue   # only gaps: nothing to draw
        plen = sum(abs(d) for d in dashes) if dashes else 0.0
        for k in range(k0, k1 + 1):
            # point on line k
            px = base[0] + k * ox
            py = base[1] + k * oy
            ts = []
            for (ax, ay), (bx, by) in edges:
                ex, ey = bx - ax, by - ay
                den = dx * ey - dy * ex
                if abs(den) < 1e-15:
                    continue
                # count an edge once, when its ends are on opposite sides (a vertex the line only touches: 0 or 2)
                if ((ax - px) * nx + (ay - py) * ny > 0) != ((bx - px) * nx + (by - py) * ny > 0):
                    ts.append(((ax - px) * ey - (ay - py) * ex) / den)
            ts.sort()
            for j in range(0, len(ts) - 1, 2):
                ta, tb = ts[j], ts[j + 1]
                if tb - ta < 1e-12:
                    continue
                if not dashes or plen <= 0:
                    segs.append(((px + dx * ta, py + dy * ta), (px + dx * tb, py + dy * tb)))
                else:
                    # dashes start at the line's base point (offset by k * shift)
                    start0 = k * shift
                    if (tb - ta) / plen > max_segments:
                        return None
                    pos = ta - ((ta - start0) % plen)
                    guard = 0
                    while pos < tb and guard < 100000:
                        for dl in dashes:
                            seg_a, seg_b = pos, pos + abs(dl)
                            if dl >= 0:
                                a_, b_ = max(seg_a, ta), min(seg_b if dl > 0 else seg_a, tb)
                                if dl == 0:
                                    if ta <= seg_a <= tb:
                                        segs.append(((px + dx * seg_a, py + dy * seg_a),
                                                     (px + dx * seg_a, py + dy * seg_a)))
                                elif a_ < b_:
                                    segs.append(((px + dx * a_, py + dy * a_), (px + dx * b_, py + dy * b_)))
                            pos = seg_b
                            guard += 1
                    if len(segs) > max_segments:
                        return None
            if len(segs) > max_segments:
                return None
    return segs


# --------------------------------------------------------------------------------------------- extents
def prim_points(prims, out=None):
    out = [] if out is None else out
    for p in prims:
        t = p[0]
        if t == "L":
            out.extend(p[1])
        elif t == "F":
            for r in p[1]:
                out.extend(r)
        elif t == "T":
            x, y, h = p[1], p[2], p[3]
            n = len(p[5])
            w = 0.6 * h * n * p[9]
            a = p[4]
            out.append((x, y))
            out.append((x + w * math.cos(a), y + w * math.sin(a)))
            out.append((x - h * math.sin(a), y + h * math.cos(a)))
        elif t == "C":
            x0, y0, x1, y1 = p[1]
            out.extend([(x0, y0), (x1, y1)])
    return out


def _proj(p, u, q):
    """Point on the line through p with direction u closest to q."""
    t = (q[0] - p[0]) * u[0] + (q[1] - p[1]) * u[1]
    return (p[0] + u[0] * t, p[1] + u[1] * t)


def extents(prims, trim=True):
    """Bounding box of the drawing. With trim, a few far-away stray objects are left out (returned count)."""
    pts = prim_points(prims)
    pts = [p for p in pts if math.isfinite(p[0]) and math.isfinite(p[1])]
    if not pts:
        return None, 0
    xs = sorted(p[0] for p in pts)
    ys = sorted(p[1] for p in pts)
    full = (xs[0], ys[0], xs[-1], ys[-1])
    if not trim or len(pts) < 50:
        return full, 0
    n = len(xs)
    lo, hi = int(n * 0.005), int(n * 0.995) - 1
    core = (xs[lo], ys[lo], xs[hi], ys[hi])
    cw, ch = core[2] - core[0], core[3] - core[1]
    fw, fh = full[2] - full[0], full[3] - full[1]
    size = max(cw, ch)
    if size <= 0:
        return full, 0
    if max(fw, fh) > 20 * size:
        pad = 0.25 * size
        box = (core[0] - pad, core[1] - pad, core[2] + pad, core[3] + pad)
        inside_x = [x for x in xs if box[0] <= x <= box[2]]
        inside_y = [y for y in ys if box[1] <= y <= box[3]]
        if inside_x and inside_y:
            far = sum(1 for p in pts if not (box[0] <= p[0] <= box[2] and box[1] <= p[1] <= box[3]))
            return (min(inside_x), min(inside_y), max(inside_x), max(inside_y)), far
    return full, 0
