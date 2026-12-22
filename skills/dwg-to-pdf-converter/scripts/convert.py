#!/usr/bin/env python3
"""Convert DWG and DXF drawings to PDF, SVG or PNG, without CAD software.

Reads DWG files from release 13 (1994) to the current 2018 format (2018 to 2026 programs still save
it), and ASCII or binary DXF. Every drawing gets:
  <name>.pdf                    one page per sheet: the model and each paper layout (title blocks,
                                viewports), vector lines and real text, zoomable
  <name>-<page>.svg / .png      one file per page with --to svg or --to png
A conversion-report.csv lists every file, the pages written and anything that went wrong.

Examples:
  python3 convert.py plan.dwg -o converted                      # PDF of the model and all layouts
  python3 convert.py plan.dwg -o converted --to pdf,png --dpi 200
  python3 convert.py drawings/ -o converted --layout layouts    # a folder, paper layouts only
  python3 convert.py plan.dwg -o converted --layout Model --paper a3 --colors mono
  python3 convert.py plan.dwg -o converted --layout Model --paper a1 --scale 100   # 1:100 on A1
  python3 convert.py site.dxf -o converted --hide-layers TEXT,DIMS

Exit code: 0 when every file converted, 1 when none did or the input/output is wrong, 3 when some
did and some didn't. Markdown summary by default, JSON with --json.
"""
import argparse
import csv
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dwgkit  # noqa: E402
import pages  # noqa: E402
import pdfout  # noqa: E402
import pngout  # noqa: E402
import svgout  # noqa: E402

FORMATS = ["pdf", "svg", "png"]


def parse_formats(value):
    if value.strip().lower() == "all":
        return list(FORMATS)
    out = []
    for part in value.split(","):
        p = part.strip().lower().lstrip(".")
        p = {"image": "png", "picture": "png", "jpg": "png", "jpeg": "png", "vector": "svg"}.get(p, p)
        if not p:
            continue
        if p not in FORMATS:
            raise argparse.ArgumentTypeError("unknown format %r (choose from pdf, svg, png, or all)" % part)
        if p not in out:
            out.append(p)
    if not out:
        raise argparse.ArgumentTypeError("no formats given")
    return out


def parse_list(value):
    return [x.strip() for x in (value or "").split(",") if x.strip()]


def parse_window(value):
    try:
        v = [float(x) for x in value.replace(";", ",").split(",")]
        if len(v) != 4:
            raise ValueError
    except ValueError:
        raise argparse.ArgumentTypeError("--window needs four numbers: x1,y1,x2,y2 in drawing units")
    return (min(v[0], v[2]), min(v[1], v[3]), max(v[0], v[2]), max(v[1], v[3]))


def parse_scale(value):
    s = value.strip().replace(" ", "")
    if ":" in s:
        a, b = s.split(":", 1)
        try:
            a, b = float(a), float(b)
        except ValueError:
            raise argparse.ArgumentTypeError("--scale looks like 1:100 or 100")
        if a <= 0 or b <= 0:
            raise argparse.ArgumentTypeError("--scale must be positive")
        return b / a
    try:
        v = float(s)
    except ValueError:
        raise argparse.ArgumentTypeError("--scale looks like 1:100 or 100")
    if v <= 0:
        raise argparse.ArgumentTypeError("--scale must be positive")
    return v


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 epilog=__doc__.split("\n\n", 1)[1], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+", help=".dwg or .dxf files, folders, or .zip files of drawings")
    ap.add_argument("-o", "--out", required=True, help="output folder (created if needed)")
    ap.add_argument("--to", type=parse_formats, default=["pdf"], help="pdf (default), svg, png, a list, or all")
    ap.add_argument("--layout", default="all",
                    help="all (model + layouts, default), model, layouts, or layout names separated by commas")
    ap.add_argument("--paper", default="auto",
                    help="auto (layouts use their own paper, the model fits A4/Letter), a4, a3, a1, letter, "
                         "tabloid, arch-d, 420x297mm, 11x17in, or fit (page sized to the drawing)")
    ap.add_argument("--orientation", choices=["auto", "landscape", "portrait"], default="auto")
    ap.add_argument("--margin", type=float, default=10.0, help="margin in mm for model pages (default 10)")
    ap.add_argument("--scale", type=parse_scale, help="print scale for the model, like 1:100 or 50 (needs units)")
    ap.add_argument("--units", help="drawing units for --scale when the file doesn't say: mm, cm, m, in, ft")
    ap.add_argument("--colors", choices=["color", "mono", "gray"], default="color",
                    help="color (white lines print black), mono (all black, like a plot), gray")
    ap.add_argument("--background", choices=["white", "black"], default="white")
    ap.add_argument("--layers", type=parse_list, default=[], help="only these layers (comma separated)")
    ap.add_argument("--hide-layers", type=parse_list, default=[], help="leave these layers out")
    ap.add_argument("--include-nonplot", action="store_true", help="also draw layers marked not to plot")
    ap.add_argument("--no-linetypes", action="store_true", help="draw dashed lines solid")
    ap.add_argument("--lineweight-scale", type=float, default=1.0, help="make every line thicker or thinner")
    ap.add_argument("--window", type=parse_window, help="model area to show: x1,y1,x2,y2 in drawing units")
    ap.add_argument("--all-extents", action="store_true",
                    help="keep far-away stray objects in the model view (normally trimmed and reported)")
    ap.add_argument("--dpi", type=float, default=150, help="PNG resolution (default 150)")
    ap.add_argument("--width", type=int, help="PNG width in pixels (overrides --dpi)")
    ap.add_argument("--overwrite", action="store_true", help="replace earlier results in the output folder")
    ap.add_argument("--json", action="store_true", help="print a JSON summary instead of Markdown")
    return ap


def convert_one(name, data, args, out_dir, used_stems=None):
    t0 = time.time()
    dr = dwgkit.open_drawing(data, name)
    opts = {"colors": args.colors, "layers": args.layers, "hide_layers": args.hide_layers,
            "include_nonplot": args.include_nonplot, "linetypes": not args.no_linetypes,
            "lineweight_scale": args.lineweight_scale,
            "background": (0, 0, 0) if args.background == "black" else (255, 255, 255)}
    page_scenes = dwgkit.build_pages(dr, args.layout, opts)
    paper = pages.parse_paper(args.paper)
    unit, umm, how = dwgkit.drawing_units(dr, args.units)
    rec = {"file": name, "status": "ok", "format": "%s %s (%s)" % (dr.source_format, dr.version, dr.release),
           "pages": [], "outputs": [], "notes": list(dr.notes), "not_drawn": {}, "units": unit,
           "units_source": how}
    if args.scale and how.startswith("guessed"):
        rec["notes"].append("drawing units %s were %s; pass --units if the scale is wrong" % (unit, how))
    metric = dr.measurement != "imperial"
    built = []
    for pname, sc in page_scenes:
        is_model = pname == "Model" and sc.page_mm is None
        pap = paper
        if pap == "auto" and not is_model:
            pap = "layout"
        win = args.window if is_model else None
        page = pages.layout_page(sc, pap, args.orientation, args.margin, metric, win,
                                 trim=not args.all_extents, scale=args.scale if is_model else None,
                                 units_mm=umm)
        for k, v in sc.not_drawn.items():
            rec["not_drawn"][k] = max(rec["not_drawn"].get(k, 0), v)
        for n in sc.notes:
            if n not in rec["notes"]:
                rec["notes"].append(n)
        if page is None:
            rec["notes"].append("%s: nothing to draw" % pname)
            continue
        if page.far:
            rec["notes"].append("%s: %d far-away stray object point(s) were left out of the view so the drawing "
                                "isn't tiny; use --all-extents to include them" % (pname, page.far))
        if page.scale_note:
            rec["notes"].append("%s: %s" % (pname, page.scale_note))
        built.append((pname, page))
        rec["pages"].append({"name": pname, "paper_mm": [round(page.w, 1), round(page.h, 1)],
                             "objects": sum(sc.counts.values()) if sc.counts else None})
    if not built:
        why = "nothing to draw: the drawing is empty, or every layer is off or hidden"
        kinds = dict(dr.skipped)
        for k, v in rec["not_drawn"].items():
            kinds[k] = kinds.get(k, 0) + v
        if kinds:
            why = "nothing this tool can draw: the drawing only holds %s" % ", ".join(
                "%s x%d" % kv for kv in sorted(kinds.items()))
        elif args.layers or args.hide_layers:
            why = "nothing to draw with these layer choices (check the names with info.py --layers)"
        extra = [n for n in dr.notes if "ends early" in n]
        raise dwgkit.InputError(why + ("; " + extra[0] if extra else ""))
    stem = dwgkit.safe_name(os.path.splitext(os.path.basename(name))[0], "drawing")
    if used_stems is not None:
        base, ext = stem, os.path.splitext(name)[1].lstrip(".").lower()
        if stem.lower() in used_stems:
            stem = "%s-%s" % (base, ext or "2")
        i = 2
        while stem.lower() in used_stems:
            stem = "%s-%s%d" % (base, ext, i)
            i += 1
        used_stems.add(stem.lower())
    targets = []
    if "pdf" in args.to:
        targets.append((stem + ".pdf", "pdf", None))
    for fmt in ("svg", "png"):
        if fmt in args.to:
            used = set()
            for pname, page in built:
                base = stem if len(built) == 1 else "%s-%s" % (stem, dwgkit.safe_name(pname))
                b2, i = base, 2
                while b2.lower() in used:
                    b2 = "%s-%d" % (base, i)
                    i += 1
                used.add(b2.lower())
                targets.append((b2 + "." + fmt, fmt, page))
    for fn, _f, _p in targets:
        if os.path.exists(os.path.join(out_dir, fn)) and not args.overwrite:
            raise dwgkit.InputError("%s already exists in the output folder (use --overwrite)" % fn)
    bg = (0, 0, 0) if args.background == "black" else None
    for fn, fmt, page in targets:
        path = os.path.join(out_dir, fn)
        if fmt == "pdf":
            w = pdfout.PdfWriter(title=stem, background=bg)
            for _pn, pg in built:
                w.add(pg)
            data_out = w.bytes()
            if w.unprintable[0]:
                rec["notes"].append("%d character(s) outside the PDF's Western font were shown as ?; "
                                    "the SVG output keeps them" % w.unprintable[0])
        elif fmt == "svg":
            data_out = svgout.page_svg(page, title=stem, background=bg)
        else:
            data_out = pngout.render(page, dpi=args.dpi, width_px=args.width,
                                     background=bg or (255, 255, 255))
        with open(path, "wb") as fh:
            fh.write(data_out)
        rec["outputs"].append(fn)
    for k, v in dr.skipped.items():
        rec["not_drawn"][k] = max(rec["not_drawn"].get(k, 0), v)
    rec["seconds"] = round(time.time() - t0, 1)
    if dr.read_errors:
        rec["status"] = "partial"
    return rec


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.width is not None and args.width < 16:
        print("--width must be at least 16 pixels", file=sys.stderr)
        return 1
    if not 0 <= args.margin <= 50:
        print("--margin must be between 0 and 50 mm", file=sys.stderr)
        return 1
    if not 10 <= args.dpi <= 1200:
        print("--dpi must be between 10 and 1200", file=sys.stderr)
        return 1
    try:
        pages.parse_paper(args.paper)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 1
    items, bad = dwgkit.gather(args.inputs)
    if not items:
        msg = "; ".join("%s: %s" % b for b in bad) or "no input files"
        print("Nothing to convert: %s" % msg, file=sys.stderr)
        return 1
    out_dir = os.path.abspath(args.out)
    for p in args.inputs:
        if os.path.isdir(p) and os.path.abspath(p) == out_dir:
            print("Choose an output folder that is not the input folder.", file=sys.stderr)
            return 1
    try:
        os.makedirs(out_dir, exist_ok=True)
    except OSError as e:
        print("Can't create the output folder: %s" % e, file=sys.stderr)
        return 1
    records = []
    used = set()
    for name, load in items:
        try:
            rec = convert_one(name, load(), args, out_dir, used)
        except dwgkit.InputError as e:
            rec = {"file": name, "status": "failed", "reason": str(e), "outputs": [], "pages": [], "notes": []}
        except OSError as e:
            rec = {"file": name, "status": "failed", "reason": "can't read or write: %s" % e, "outputs": [],
                   "pages": [], "notes": []}
        except Exception as e:  # keep going with the other files; never lose the whole batch
            rec = {"file": name, "status": "failed", "outputs": [], "pages": [], "notes": [],
                   "reason": "unexpected problem while drawing (%s: %s)" % (type(e).__name__, str(e)[:200])}
        records.append(rec)
    for b in bad:
        records.append({"file": b[0], "status": "failed", "reason": b[1], "outputs": [], "pages": [], "notes": []})
    report = os.path.join(out_dir, "conversion-report.csv")
    k = 2
    while os.path.exists(report) and not args.overwrite:
        report = os.path.join(out_dir, "conversion-report-%d.csv" % k)
        k += 1
    with open(report, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["file", "status", "format", "pages", "outputs", "notes"])
        for r in records:
            w.writerow([dwgkit.csv_cell(v) for v in (
                r["file"], r["status"], r.get("format", ""), "; ".join(p["name"] for p in r["pages"]),
                "; ".join(r["outputs"]), "; ".join(([r["reason"]] if r.get("reason") else []) + r["notes"]))])
    ok = [r for r in records if r["status"] in ("ok", "partial")]
    summary = {"output_folder": out_dir, "converted": len(ok), "failed": len(records) - len(ok),
               "report": report, "files": records}
    if args.json:
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    else:
        print(markdown(summary))
    if not ok:
        return 1
    return 0 if len(ok) == len(records) else 3


def markdown(s):
    out = ["# Drawing conversion", "",
           "Converted **%d** file(s), failed **%d**. Output folder: `%s`" % (s["converted"], s["failed"],
                                                                              s["output_folder"]), ""]
    for r in s["files"]:
        if r["status"] == "failed":
            out.append("## %s: not converted" % r["file"])
            out.append("- Reason: %s" % r["reason"])
            out.append("")
            continue
        out.append("## %s" % r["file"])
        out.append("- Format: %s%s" % (r["format"], " (some objects could not be read)" if r["status"] == "partial"
                                        else ""))
        out.append("- Pages: %s" % ", ".join("%s (%gx%g mm)" % (p["name"], p["paper_mm"][0], p["paper_mm"][1])
                                             for p in r["pages"]))
        out.append("- Written: %s" % ", ".join("`%s`" % o for o in r["outputs"]))
        if r.get("not_drawn"):
            out.append("- Not drawn: %s" % ", ".join("%s x%d" % (k, v) for k, v in sorted(r["not_drawn"].items())))
        for n in r["notes"]:
            out.append("- Note: %s" % n)
        out.append("")
    out.append("Report: `%s`" % s["report"])
    return "\n".join(out)


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):  # Windows pipes default to cp1252, which can't print emoji
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
