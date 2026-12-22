#!/usr/bin/env python3
"""Pull data out of DWG and DXF drawings into a spreadsheet: all text, block attributes (title
blocks, door and equipment tags), block counts, and the layer list.

What to extract (--what, default text,attributes):
  text         every TEXT and MTEXT with its layer, position, height and sheet (Model or layout)
  attributes   one row per block insert with its attribute values (TAG=value) as columns
  blocks       each block name and how many times it is inserted, per sheet
  layers       layer name, color, on/off, frozen, plot, line type, object count

Examples:
  python3 extract.py plan.dwg -o extracted                   # text.csv + attributes.csv
  python3 extract.py drawings/ -o extracted --what all       # a folder; every table
  python3 extract.py plan.dwg --what attributes --stdout     # Markdown table on screen

Exit code: 0 when every file was read, 1 when none was, 3 when some were.
"""
import argparse
import csv
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dwgkit  # noqa: E402
from info import entity_text, where_map  # noqa: E402

KINDS = ["text", "attributes", "blocks", "layers"]


def _r(v):
    return round(v, 4) if isinstance(v, float) else v


def sheet_of(e, dr, wm):
    if e.owner in wm:
        return wm[e.owner]
    if e.space == 1:
        pb = dr.paper_block()
        return wm.get(pb.handle, "Paper") if pb else "Paper"
    return "Model"


def rows_text(name, dr, wm):
    rows = []
    for e in dr.entities.values():
        if e.kind not in ("TEXT", "MTEXT"):
            continue
        t = entity_text(e)
        if not t:
            continue
        lay = dr.layers.get(e.layer)
        p = getattr(e, "p1", None) or getattr(e, "ins", None) or (0.0, 0.0, 0.0)
        rows.append({"file": name, "sheet": sheet_of(e, dr, wm), "kind": e.kind, "layer": lay.name if lay else "",
                     "text": t, "x": _r(p[0]), "y": _r(p[1]), "height": _r(getattr(e, "height", 0.0) or 0.0)})
    rows.sort(key=lambda r: (r["sheet"] != "Model", r["sheet"], -float(r["y"] or 0), float(r["x"] or 0)))
    return rows


def rows_attributes(name, dr, wm):
    rows = []
    for e in dr.entities.values():
        if e.kind != "INSERT":
            continue
        atts = [c for c in (e.children or []) if getattr(c, "kind", "") == "ATTRIB"]
        if not atts:
            continue
        b = dr.blocks.get(getattr(e, "block", None))
        lay = dr.layers.get(e.layer)
        row = {"file": name, "sheet": sheet_of(e, dr, wm), "block": b.name if b else "?",
               "layer": lay.name if lay else "", "x": _r(e.p1[0]), "y": _r(e.p1[1])}
        for a in atts:
            tag = (getattr(a, "tag", "") or "?").strip()
            key, i = tag, 2
            while key in row:
                key = "%s_%d" % (tag, i)
                i += 1
            row[key] = entity_text(a)
        rows.append(row)
    rows.sort(key=lambda r: (r["block"].lower(), r["sheet"]))
    return rows


def rows_blocks(name, dr, wm):
    c = {}
    for e in dr.entities.values():
        if e.kind != "INSERT":
            continue
        b = dr.blocks.get(getattr(e, "block", None))
        if b is None or b.anonymous or b.name.startswith("*"):
            continue
        k = (b.name, sheet_of(e, dr, wm))
        c[k] = c.get(k, 0) + max(1, (getattr(e, "cols", 1) or 1) * (getattr(e, "rows", 1) or 1))
    return [{"file": name, "block": k[0], "sheet": k[1], "count": v}
            for k, v in sorted(c.items(), key=lambda t: (t[0][0].lower(), t[0][1]))]


def rows_layers(name, dr, wm):
    used = {}
    for e in dr.entities.values():
        used[e.layer] = used.get(e.layer, 0) + 1
    out = []
    for h, l in sorted(dr.layers.items(), key=lambda t: t[1].name.lower()):
        lt = dr.ltypes.get(l.ltype)
        col = l.color
        out.append({"file": name, "layer": l.name,
                    "color": ("#%06x" % (col & 0xFFFFFF)) if col >= 0x1000000 else col,
                    "on": l.on, "frozen": l.frozen, "locked": l.locked, "plot": l.plot,
                    "linetype": lt.name if lt else "", "objects": used.get(h, 0)})
    return out


FUNCS = {"text": rows_text, "attributes": rows_attributes, "blocks": rows_blocks, "layers": rows_layers}


def parse_what(v):
    if v.strip().lower() == "all":
        return list(KINDS)
    out = []
    for p in v.split(","):
        p = p.strip().lower()
        p = {"attribs": "attributes", "attrs": "attributes", "attribute": "attributes", "block": "blocks",
             "layer": "layers", "texts": "text"}.get(p, p)
        if not p:
            continue
        if p not in KINDS:
            raise argparse.ArgumentTypeError("unknown table %r (choose text, attributes, blocks, layers or all)" % p)
        if p not in out:
            out.append(p)
    return out or ["text", "attributes"]


def columns(rows):
    cols = []
    for r in rows:
        for k in r:
            if k not in cols:
                cols.append(k)
    return cols


def md_table(rows, limit=200):
    if not rows:
        return "_none_"
    cols = columns(rows)
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in rows[:limit]:
        out.append("| " + " | ".join(str(r.get(c, "")).replace("|", "\\|").replace("\n", " / ") for c in cols) + " |")
    if len(rows) > limit:
        out.append("\n_%d more rows in the CSV_" % (len(rows) - limit))
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], epilog=__doc__.split("\n\n", 1)[1],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+", help=".dwg or .dxf files, folders, or .zip files")
    ap.add_argument("-o", "--out", help="output folder for the CSV files (and JSON with --json)")
    ap.add_argument("--what", type=parse_what, default=["text", "attributes"],
                    help="text, attributes, blocks, layers, a list, or all (default text,attributes)")
    ap.add_argument("--stdout", action="store_true", help="print the tables as Markdown instead of writing files")
    ap.add_argument("--json", action="store_true", help="print JSON (and write <table>.json files with -o)")
    ap.add_argument("--overwrite", action="store_true", help="replace earlier CSV/JSON files in the output folder")
    a = ap.parse_args(argv)
    if not a.out and not a.stdout and not a.json:
        ap.error("give -o FOLDER, or --stdout / --json to print")
    if a.out and not a.overwrite:
        taken = [k + x for k in a.what for x in (".csv", ".json") if os.path.exists(os.path.join(a.out, k + x))]
        if taken:
            print("%s already in the output folder (use --overwrite)" % ", ".join(taken), file=sys.stderr)
            return 1
    items, bad = dwgkit.gather(a.inputs)
    tables = {k: [] for k in a.what}
    status = []
    for name, load in items:
        try:
            dr = dwgkit.open_drawing(load(), name)
            wm = where_map(dr)
            n = {k: FUNCS[k](name, dr, wm) for k in a.what}
        except (dwgkit.InputError, OSError) as e:
            status.append({"file": name, "error": str(e)})
            continue
        except Exception as e:  # one odd drawing must not stop the rest of a folder
            status.append({"file": name, "error": "unexpected problem (%s: %s)" % (type(e).__name__, str(e)[:200])})
            continue
        for k, rows in n.items():
            tables[k].extend(rows)
            n[k] = len(rows)
        status.append({"file": name, "rows": n, "notes": dr.notes})
    for p, why in bad:
        status.append({"file": p, "error": why})
    written = []
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        for k, rows in tables.items():
            path = os.path.join(a.out, k + ".csv")
            with open(path, "w", newline="", encoding="utf-8-sig") as fh:
                cols = columns(rows) or ["file"]
                w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
                w.writeheader()
                for r in rows:
                    w.writerow({c: dwgkit.csv_cell(r[c].replace("\n", " / ")) if isinstance(r.get(c), str)
                                else r.get(c, "") for c in cols})
            written.append(path)
            if a.json:
                jp = os.path.join(a.out, k + ".json")
                with open(jp, "w", encoding="utf-8") as fh:
                    json.dump(rows, fh, indent=1, ensure_ascii=False)
                written.append(jp)
    if a.json:
        print(json.dumps({"files": status, "written": written,
                          "tables": tables if not a.out else {k: len(v) for k, v in tables.items()}},
                         indent=2, ensure_ascii=False))
    else:
        out = ["# Drawing data", ""]
        for s in status:
            if s.get("error"):
                out.append("- **%s**: can't read (%s)" % (s["file"], s["error"]))
            else:
                out.append("- **%s**: %s" % (s["file"], ", ".join("%d %s rows" % (v, k) for k, v in s["rows"].items())))
        if written:
            out += ["", "Written: " + ", ".join("`%s`" % w for w in written)]
        if a.stdout:
            for k, rows in tables.items():
                out += ["", "## " + k, "", md_table(rows)]
        print("\n".join(out))
    good = [s for s in status if not s.get("error")]
    if not good:
        return 1
    return 0 if len(good) == len(status) else 3


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):  # Windows pipes default to cp1252, which can't print emoji
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
