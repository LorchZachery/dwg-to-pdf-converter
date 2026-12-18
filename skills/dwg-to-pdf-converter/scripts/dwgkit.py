"""Shared helpers for the scripts: find inputs, open DWG/DXF files, name pages."""
import io
import os
import re
import struct
import zipfile

from dwgread import DwgError, DwgReader
from dxfread import DxfError, DxfReader
import scene

EXTS = (".dwg", ".dxf")
MAX_BYTES = 400 * 1024 * 1024
UNITS_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "inch": 25.4, "ft": 304.8, "feet": 304.8,
            "foot": 304.8, "yd": 914.4, "km": 1_000_000.0, "mi": 1_609_344.0}
INSUNITS = {1: "in", 2: "ft", 3: "mi", 4: "mm", 5: "cm", 6: "m", 7: "km", 10: "yd"}


class InputError(Exception):
    pass


def gather(paths):
    """Expand files, folders and .zip files into a list of (display name, loader) for DWG/DXF files.
    Also returns a list of (name, reason) for things that were given but can't be used."""
    items, bad = [], []
    for p in paths:
        if not os.path.exists(p):
            bad.append((p, "not found"))
            continue
        if os.path.isdir(p):
            found = False
            for root, dirs, files in os.walk(p):
                dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                for f in sorted(files):
                    full = os.path.join(root, f)
                    if f.lower().endswith(EXTS) and not f.startswith("._"):
                        items.append((os.path.relpath(full, p), _file_loader(full)))
                        found = True
                    elif f.lower().endswith(".zip"):
                        n = len(items)
                        _zip_items(full, items, bad)
                        found = found or len(items) > n
            if not found:
                bad.append((p, "no .dwg or .dxf files in this folder"))
        elif p.lower().endswith(".zip"):
            n = len(items)
            _zip_items(p, items, bad)
            if len(items) == n:
                bad.append((p, "no .dwg or .dxf files in this zip"))
        else:
            items.append((os.path.basename(p), _file_loader(p)))
    return items, bad


def _file_loader(path):
    def load():
        size = os.path.getsize(path)
        if size > MAX_BYTES:
            raise InputError("file is larger than 400 MB")
        with open(path, "rb") as fh:
            return fh.read()
    return load


def _zip_items(path, items, bad):
    try:
        zf = zipfile.ZipFile(path)
        names = zf.namelist()
    except (zipfile.BadZipFile, OSError) as e:
        bad.append((path, "damaged zip file (%s)" % e))
        return
    base = os.path.basename(path)
    for n in sorted(names):
        leaf = n.rsplit("/", 1)[-1]
        if not n.lower().endswith(EXTS) or "__MACOSX" in n or leaf.startswith("._"):
            continue

        def load(n=n):
            info = zf.getinfo(n)
            if info.file_size > MAX_BYTES:
                raise InputError("file is larger than 400 MB")
            return zf.read(n)
        items.append((base + "/" + n, load))


def sniff(data):
    head = data[:6]
    if head.startswith(b"AC10") or head.startswith(b"AC1."):
        return "dwg"
    if data[:22] == b"AutoCAD Binary DXF\r\n\x1a\x00":
        return "dxf"
    txt = data[:4096].lstrip(b"\xef\xbb\xbf").lstrip()
    if re.match(rb"0\s*[\r\n]+\s*SECTION", txt) or re.match(rb"999\s*[\r\n]", txt):
        return "dxf"
    if head.startswith(b"MC0.0"):
        return "dwg"   # earliest drafts; the reader explains
    return "dwg"


def open_drawing(data, name="drawing"):
    """Read DWG or DXF bytes into a cadmodel.Drawing. Raises InputError with a plain reason."""
    if not data:
        raise InputError("the file is empty (0 bytes); it may not have finished copying or downloading")
    for magic, what in ((b"\xff\xd8\xff", "a JPEG picture"), (b"\x89PNG", "a PNG picture"), (b"GIF8", "a GIF picture"),
                        (b"(DWF V", "a DWF file (a published drawing; open it in a DWF viewer)"),
                        (b"\xd0\xcf\x11\xe0", "an older Office or DGN file, not a drawing this tool reads"),
                        (b"Rar!", "a RAR archive; unpack it first")):
        if data.startswith(magic):
            raise InputError("this is %s, not a DWG or DXF drawing" % what)
    kind = sniff(data)
    try:
        if kind == "dxf":
            return DxfReader(data, name).read()
        return DwgReader(data).read()
    except (DwgError, DxfError) as e:
        raise InputError(str(e))
    except struct.error:
        raise InputError("damaged drawing: the file ends early or its data is broken (was it copied or "
                         "downloaded completely?)")
    except (IndexError, ValueError, KeyError, OverflowError, MemoryError, RecursionError, ZeroDivisionError,
            TypeError, AttributeError) as e:
        raise InputError("damaged or unsupported drawing (%s)" % (type(e).__name__,))


def drawing_units(dr, override=None):
    """Return (unit name, mm per unit, how it was decided)."""
    if override:
        u = override.lower()
        if u not in UNITS_MM:
            raise InputError("unknown unit %r (use mm, cm, m, in or ft)" % override)
        return u, UNITS_MM[u], "given"
    u = INSUNITS.get(dr.insunits)
    if u:
        return u, UNITS_MM[u], "drawing setting"
    if dr.measurement == "imperial":
        return "in", 25.4, "guessed from the imperial measurement setting"
    return "mm", 1.0, "guessed, the file has no unit setting"


def csv_cell(v):
    """Text from a drawing can start like a spreadsheet formula (=HYPERLINK...); make Excel show it as text."""
    if isinstance(v, str) and (v[:1] in ("=", "+", "@", "\t", "\r") or
                               (v[:1] == "-" and not re.fullmatch(r"-\d+(\.\d+)?", v))):
        return "'" + v
    return v


def safe_name(s, fallback="page"):
    s = re.sub(r"[^\w\-. ]+", "_", s, flags=re.UNICODE).strip(" ._")
    return (s or fallback)[:80]


def build_pages(dr, which="all", opts=None):
    """Return a list of (page name, Scene) for the model and/or layouts.
    which: 'all' (model + every layout with something on it), 'model', 'layouts', or a layout name."""
    b = scene.Builder(dr, opts or {})
    out = []
    lays = dr.layout_list()
    w = (which or "all").strip()
    wl = w.lower()
    if wl in ("all", "model"):
        sc = b.model()
        if sc.prims or wl == "model":
            out.append(("Model", sc))
    if wl in ("all", "layouts"):
        for lay, blk in lays:
            sc = b.layout(lay, blk)
            if _has_content(sc):
                out.append((lay.name or "Layout", sc))
    if wl not in ("all", "model", "layouts"):
        names = [x.strip().lower() for x in w.split(",") if x.strip()]
        known = {lay.name.lower(): (lay, blk) for lay, blk in lays}
        for n in names:
            if n == "model":
                out.append(("Model", b.model()))
            elif n in known:
                lay, blk = known[n]
                out.append((lay.name, b.layout(lay, blk)))
            else:
                raise InputError("no layout named %r (layouts: %s)" % (
                    n, ", ".join(["Model"] + [l.name for l, _ in lays])))
    return out


def _has_content(sc):
    """A layout with only its own viewport frame or nothing at all is not worth a page."""
    def count(prims):
        n = 0
        for p in prims:
            if p[0] == "C":
                n += count(p[2])
            else:
                n += 1
        return n
    return count(sc.prims) > 0
