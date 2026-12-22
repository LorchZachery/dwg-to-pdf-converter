#!/usr/bin/env python3
"""Inspect DWG and DXF drawings before converting: version, units, layouts and paper sizes, layers,
blocks, object counts, model extents, a text sample, and anything that can't be read.

Examples:
  python3 info.py plan.dwg
  python3 info.py drawings/ --json
  python3 info.py plan.dwg --layers --blocks          # full layer and block lists
  python3 info.py plan.dwg --preview previews/        # save the thumbnail stored in the DWG

Exit code: 0 when every file was read, 1 when none was, 3 when some were. Markdown by default, JSON
with --json.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dwgkit  # noqa: E402
import scene  # noqa: E402


def where_map(dr):
    """block handle -> 'Model', a layout name, or 'block NAME'."""
    m = {}
    lay_by_block = {lay.block: lay.name for lay in dr.layouts.values()}
    model = dr.model_block()
    for h, b in dr.blocks.items():
        if b is model:
            m[h] = "Model"
        elif h in lay_by_block:
            m[h] = lay_by_block[h]
        else:
            m[h] = "block " + (b.name or "?")
    return m


def entity_text(e):
    """Plain text of a TEXT/MTEXT/ATTRIB/ATTDEF entity, or ''."""
    t = getattr(e, "text", "") or ""
    if not t:
        return ""
    if e.kind == "MTEXT" or getattr(e, "mtext", None):
        return "\n".join(scene.mtext_plain(t)).strip()
    return scene.text_codes(t).strip()


def describe(name, dr, opts):
    unit, umm, how = dwgkit.drawing_units(dr)
    wm = where_map(dr)
    model = dr.model_block()
    rec = {"file": name, "format": dr.source_format, "version": dr.version, "release": dr.release,
           "codepage": dr.codepage, "units": unit, "units_source": how,
           "measurement": dr.measurement or "unknown"}
    counts = model and dr.counts(model) or {}
    rec["model_objects"] = sum(counts.values())
    rec["model_counts"] = dict(sorted(counts.items(), key=lambda t: -t[1]))
    b = scene.Builder(dr)
    sc = b.model()
    box, far = scene.extents(sc.prims, trim=True)
    rec["model_extents"] = [round(v, 3) for v in box] if box else None
    rec["model_far_away_points"] = far
    if box:
        rec["model_size"] = "%s x %s %s" % (_g(box[2] - box[0]), _g(box[3] - box[1]), unit)
    lays = []
    for lay, blk in dr.layout_list():
        c = dr.counts(blk)
        pw, ph = lay.paper_w, lay.paper_h
        if lay.rotation in (1, 3):
            pw, ph = ph, pw
        lays.append({"name": lay.name, "paper": lay.paper_name or "",
                     "paper_mm": [round(pw, 1), round(ph, 1)],
                     "viewports": c.get("VIEWPORT", 0), "objects": sum(c.values())})
    rec["layouts"] = lays
    used = {}
    for e in dr.entities.values():
        used[e.layer] = used.get(e.layer, 0) + 1
    layers = []
    for h, l in sorted(dr.layers.items(), key=lambda t: t[1].name.lower()):
        layers.append({"name": l.name, "on": l.on, "frozen": l.frozen, "plot": l.plot, "color": l.color,
                       "objects": used.get(h, 0)})
    rec["layer_count"] = len(layers)
    rec["layers_off_or_frozen"] = [l["name"] for l in layers if not l["on"] or l["frozen"]]
    if opts.layers:
        rec["layers"] = layers
    inserts = {}
    for e in dr.entities.values():
        if e.kind == "INSERT":
            inserts[getattr(e, "block", None)] = inserts.get(getattr(e, "block", None), 0) + 1
    blocks = []
    for h, bl in dr.blocks.items():
        if bl.name.startswith("*") or bl.anonymous or wm.get(h, "").startswith("block ") is False:
            continue
        blocks.append({"name": bl.name, "inserted": inserts.get(h, 0), "objects": len(bl.entities),
                       "xref": bl.xref_path if bl.xref else ""})
    blocks.sort(key=lambda t: (-t["inserted"], t["name"].lower()))
    rec["block_count"] = len(blocks)
    rec["xrefs"] = [b_["name"] + (" (" + b_["xref"] + ")" if b_["xref"] else "") for b_ in blocks if b_["xref"]]
    if opts.blocks:
        rec["blocks"] = blocks
    texts = []
    nt = 0
    for e in dr.entities.values():
        if e.kind in ("TEXT", "MTEXT", "ATTRIB"):
            t = entity_text(e)
            if t:
                nt += 1
                if len(texts) < opts.text:
                    texts.append(t.replace("\n", " / ")[:120])
    rec["text_objects"] = nt
    rec["text_sample"] = texts
    rec["not_drawn"] = sc.not_drawn
    rec["skipped_objects"] = dr.skipped
    rec["unreadable_objects"] = dr.read_errors
    rec["notes"] = list(dr.notes) + [n for n in sc.notes if n not in dr.notes]
    rec["preview"] = dr.preview[0] if dr.preview else None
    if opts.preview and dr.preview:
        os.makedirs(opts.preview, exist_ok=True)
        stem = dwgkit.safe_name(os.path.splitext(os.path.basename(name))[0], "drawing")
        path = os.path.join(opts.preview, "%s-thumbnail.%s" % (stem, dr.preview[0]))
        with open(path, "wb") as fh:
            fh.write(dr.preview[1])
        rec["preview_saved"] = path
    return rec


def _g(v):
    return ("%.3f" % v).rstrip("0").rstrip(".")


def markdown(recs):
    out = ["# Drawing info", ""]
    for r in recs:
        if r.get("error"):
            out += ["## %s: can't read" % r["file"], "- Reason: %s" % r["error"], ""]
            continue
        out.append("## %s" % r["file"])
        out.append("- Format: %s %s (%s), text encoding %s" % (r["format"], r["version"], r["release"],
                                                              r["codepage"]))
        out.append("- Units: %s (%s)" % (r["units"], r["units_source"]))
        out.append("- Model: %d objects%s" % (r["model_objects"],
                                               (", size " + r["model_size"]) if r.get("model_size") else ""))
        if r["model_counts"]:
            out.append("  - " + ", ".join("%s %d" % kv for kv in list(r["model_counts"].items())[:12]))
        if r["model_far_away_points"]:
            out.append("  - %d far-away stray point(s) are trimmed from the model view" % r["model_far_away_points"])
        if r["layouts"]:
            out.append("- Layouts (paper sheets): " + "; ".join(
                "%s (%s%gx%g mm, %d viewport(s), %d objects)" % (
                    l["name"], (l["paper"] + ", ") if l["paper"] else "", l["paper_mm"][0], l["paper_mm"][1],
                    l["viewports"], l["objects"]) for l in r["layouts"]))
        else:
            out.append("- Layouts: none besides Model")
        out.append("- Layers: %d%s" % (r["layer_count"], ("; off or frozen: " + ", ".join(r["layers_off_or_frozen"][:20]))
                                        if r["layers_off_or_frozen"] else ""))
        for l in r.get("layers", []):
            out.append("  - %s: %d objects%s%s%s" % (l["name"], l["objects"], "" if l["on"] else ", off",
                                                    ", frozen" if l["frozen"] else "",
                                                    "" if l["plot"] else ", not plotted"))
        out.append("- Blocks: %d" % r["block_count"])
        for b in r.get("blocks", []):
            out.append("  - %s: inserted %d time(s), %d objects%s" % (b["name"], b["inserted"], b["objects"],
                                                                     ", xref " + b["xref"] if b["xref"] else ""))
        if r["xrefs"]:
            out.append("- External references (not inside this file): " + ", ".join(r["xrefs"]))
        out.append("- Text objects: %d" % r["text_objects"])
        for t in r["text_sample"]:
            out.append("  - %s" % t)
        if r["not_drawn"]:
            out.append("- Not drawn: " + ", ".join("%s x%d" % kv for kv in sorted(r["not_drawn"].items())))
        if r["skipped_objects"]:
            out.append("- Objects this reader skips: " + ", ".join(
                "%s x%d" % kv for kv in sorted(r["skipped_objects"].items())))
        if r["unreadable_objects"]:
            out.append("- Unreadable objects: %d" % r["unreadable_objects"])
        if r["preview"]:
            out.append("- Thumbnail stored in file: %s%s" % (r["preview"], (", saved to `%s`" % r["preview_saved"])
                                                            if r.get("preview_saved") else ""))
        for n in r["notes"]:
            out.append("- Note: %s" % n)
        out.append("")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], epilog=__doc__.split("\n\n", 1)[1],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="*", help=".dwg or .dxf files, folders, or .zip files")
    ap.add_argument("--layers", action="store_true", help="list every layer")
    ap.add_argument("--blocks", action="store_true", help="list every block")
    ap.add_argument("--text", type=int, default=10, help="how many text lines to show (default 10)")
    ap.add_argument("--preview", metavar="FOLDER", help="save the thumbnail image stored in each DWG here")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if not a.inputs:
        import find_files
        return find_files.main(["--json"] if a.json else [])
    items, bad = dwgkit.gather(a.inputs)
    recs = []
    for name, load in items:
        try:
            recs.append(describe(name, dwgkit.open_drawing(load(), name), a))
        except (dwgkit.InputError, OSError) as e:
            recs.append({"file": name, "error": str(e)})
        except Exception as e:  # one odd drawing must not stop the rest of a folder
            recs.append({"file": name, "error": "unexpected problem (%s: %s)" % (type(e).__name__, str(e)[:200])})
    for p, why in bad:
        recs.append({"file": p, "error": why})
    print(json.dumps(recs, indent=2, ensure_ascii=False) if a.json else markdown(recs))
    good = [r for r in recs if not r.get("error")]
    if not good:
        return 1
    return 0 if len(good) == len(recs) else 3


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):  # Windows pipes default to cp1252, which can't print emoji
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
