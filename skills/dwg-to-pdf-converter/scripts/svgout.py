"""SVG writer for drawing pages (standard library only). One SVG per page, sized in millimetres."""
import math
from xml.sax.saxutils import escape

from pages import dash_mm, text_anchor


def _n(v):
    if abs(v) < 1e-6:
        return "0"
    s = ("%.3f" % v).rstrip("0").rstrip(".")
    return s if s not in ("-0", "") else "0"


def _rgb(c):
    return "#%02x%02x%02x" % tuple(int(v) for v in c)


def _clean(s):
    return "".join(ch for ch in s if ch in "\t\n" or ord(ch) >= 32)


def page_svg(page, title="", min_line_mm=0.08, background=None):
    k = page.k
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<svg xmlns="http://www.w3.org/2000/svg" width="%smm" height="%smm" viewBox="0 0 %s %s">' % (
               _n(page.w), _n(page.h), _n(page.w), _n(page.h))]
    if title:
        out.append("<title>%s</title>" % escape(_clean(title)))
    bg = background or (255, 255, 255)
    out.append('<rect width="100%%" height="100%%" fill="%s"/>' % _rgb(bg))
    out.append('<g fill="none" stroke-linecap="round" stroke-linejoin="round" '
               'font-family="Helvetica, Arial, sans-serif">')
    clip_n = [0]

    def P(x, y):
        return page.xy(x, y)

    def emit(prims):
        for p in prims:
            t = p[0]
            if t == "L":
                rgb, lw_mm, dash, alpha, ww = p[3]
                w = max(ww * k if ww else lw_mm, min_line_mm)
                pts = p[1]
                d = "M" + " L".join("%s %s" % tuple(_n(v) for v in P(*q)) for q in pts)
                if len(pts) == 2 and pts[0] == pts[1]:
                    x, y = P(*pts[0])
                    d = "M%s %s h0.01" % (_n(x), _n(y))
                if p[2]:
                    d += " Z"
                a = ['d="%s"' % d, 'stroke="%s"' % _rgb(rgb), 'stroke-width="%s"' % _n(w)]
                dm = dash_mm(dash, k) if dash else None
                if dm:
                    a.append('stroke-dasharray="%s"' % " ".join(_n(v) for v in dm))
                if alpha < 0.995:
                    a.append('stroke-opacity="%s"' % _n(alpha))
                out.append("<path %s/>" % " ".join(a))
            elif t == "F":
                d = []
                for ring in p[1]:
                    d.append("M" + " L".join("%s %s" % tuple(_n(v) for v in P(*q)) for q in ring) + " Z")
                a = ['d="%s"' % " ".join(d), 'fill="%s"' % _rgb(p[2]), 'fill-rule="evenodd"', 'stroke="none"']
                if p[3] < 0.995:
                    a.append('fill-opacity="%s"' % _n(p[3]))
                out.append("<path %s/>" % " ".join(a))
            elif t == "T":
                _t, x, y, h, rot, text, rgb, hal, val, wf, alpha = p
                size, bx, by = text_anchor(x, y, h, rot, text, hal, val, wf)
                fs = size * k
                if fs < 0.1 or not text.strip():
                    continue
                X, Y = P(bx, by)
                tr = "translate(%s %s)" % (_n(X), _n(Y))
                deg = math.degrees(rot)
                if abs(deg) > 1e-4:
                    tr += " rotate(%s)" % _n(-deg)
                if abs(wf - 1) > 1e-4:
                    tr += " scale(%s 1)" % _n(wf)
                a = ['transform="%s"' % tr, 'font-size="%s"' % _n(fs), 'fill="%s"' % _rgb(rgb),
                     'stroke="none"', 'xml:space="preserve"']
                if alpha < 0.995:
                    a.append('fill-opacity="%s"' % _n(alpha))
                out.append("<text %s>%s</text>" % (" ".join(a), escape(_clean(text))))
            elif t == "C":
                x0, y0, x1, y1 = p[1]
                ax, ay = P(x0, y1)
                bx, by = P(x1, y0)
                clip_n[0] += 1
                cid = "c%d" % clip_n[0]
                out.append('<clipPath id="%s"><rect x="%s" y="%s" width="%s" height="%s"/></clipPath>' % (
                    cid, _n(min(ax, bx)), _n(min(ay, by)), _n(abs(bx - ax)), _n(abs(by - ay))))
                out.append('<g clip-path="url(#%s)">' % cid)
                emit(p[2])
                out.append("</g>")

    emit(page.scene.prims)
    out.append("</g></svg>")
    return "\n".join(out).encode("utf-8")
