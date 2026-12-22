---
name: dwg-to-pdf-converter
description: "DWG and DXF converter and viewer that runs tested scripts on the real CAD drawing instead of guessing. Use it whenever a message mentions a .dwg or .dxf file or a CAD drawing, even if the file is not attached yet: convert this dwg to pdf, dxf to pdf, dwg or dxf to png, jpg, an image or a picture to text or send to a contractor, dwg to svg, open or view a dwg without AutoCAD (on Mac or Windows), what is in this CAD file, print a sheet to scale like 1:100 on A1 or ARCH D, black and white plots, show or hide layers, or pull title block attributes, text, block counts and layers into a CSV spreadsheet. Floor plans, site plans, surveys, shop drawings and title block sheets from AutoCAD, BricsCAD, DraftSight, ZWCAD, LibreCAD or an architect. Reads DWG release 13 to the 2018 format, ASCII and binary DXF, single files, folders and .zip files. Draws model space and every paper layout with viewports, blocks, hatches, dimensions and line types, and reports anything it could not draw."
license: MIT
compatibility: Python 3.9+ standard library only. Works offline on Mac, Windows and Linux; no CAD program, no account, no upload.
metadata:
  author: Lorch Labs LLC
  version: "1.1.0"
---

# DWG to PDF Converter

View and convert `.dwg` and `.dxf` CAD drawings with deterministic scripts. A DWG is a compressed binary file: **never try to read one in the chat, guess what it shows, or describe a drawing you have not converted**. Run the scripts, then report what they printed.

## Ground rules (always)

- **Inspect first.** Run `info.py` on the input. It names the DWG version, units, the layouts (paper sheets) with their paper size and viewports, layers that are off or frozen, blocks, external references, a text sample, and anything the reader skips.
- **Never change the user's files.** The scripts only read drawings and write into a new output folder (`-o`). `convert.py` and `extract.py` refuse to replace earlier results unless `--overwrite`.
- **Report every count and note** the scripts print: files converted and failed, pages, objects not drawn (3D solids, external pictures, xrefs), stray objects trimmed from the view, characters the PDF font couldn't show. Never summarize a note away.
- **Set expectations about the look.** Lines, arcs, hatches, text, dimensions, blocks, layouts and viewports are drawn as vectors, but CAD fonts (SHX and TrueType) are shown in Helvetica, so text width can differ slightly; 3D solids, regions, external reference files, raster pictures and PDF underlays are not inside the DWG data this tool can draw. Say so before the user relies on the output.
- **Look at the result** when you can (open the PDF or PNG) before you say it is right.

## Scripts

All scripts take files, folders or .zip files, print Markdown by default and JSON with `--json`, and exit 0 (all good), 3 (some files failed) or 1 (nothing worked or bad arguments). Run them with `python3 scripts/NAME.py --help` for every option. On Windows, use `py` (or `python`) if `python3` isn't found.

**The user didn't say where the file is?** Don't ask for a path. Run `info.py` with no file (or `find_files.py`, with a folder to look in another place): it lists the likely files in Downloads, Desktop and Documents, newest first, with the next command. Name the one you are about to use, so the user can say if it's the wrong one. It reads only file names and the names inside zips.

| Script | What it does |
|---|---|
| `info.py` | Version, units, layouts and paper sizes, layers, blocks, xrefs, object counts, text sample, skipped objects. `--layers`, `--blocks` for full lists, `--preview FOLDER` saves the thumbnail stored in the DWG. |
| `convert.py` | DWG or DXF to PDF (default), SVG or PNG. One PDF per drawing with the model and each paper layout as pages; SVG and PNG get one file per page. Writes `conversion-report.csv`. |
| `extract.py` | Text, block attributes (title blocks, tags), block counts and layers to CSV (and JSON). `--stdout` prints Markdown tables. |

## Common requests

| The user wants | Run |
|---|---|
| "Open this DWG" / "what's in it" | `info.py plan.dwg`, then `convert.py plan.dwg -o out --to pdf,png` and show the PNG |
| DWG to PDF | `convert.py plan.dwg -o out` |
| Only the printed sheets | `convert.py plan.dwg -o out --layout layouts` |
| One sheet | `convert.py plan.dwg -o out --layout "A-101"` (names come from `info.py`) |
| Black and white plot | add `--colors mono` |
| Print to scale | `convert.py plan.dwg -o out --layout model --paper a1 --scale 1:100` (add `--units mm` if `info.py` says units were guessed) |
| Model space on a set paper | `--layout model --paper a3` or `--paper tabloid`, `--paper 24x36in` |
| Zoom to an area | `--layout model --window x1,y1,x2,y2` (drawing units) |
| Hide or show layers | `--hide-layers DIMS,TEXT` or `--layers WALLS,DOORS` |
| Image for a web page or chat | `--to png --dpi 200` or `--width 2400`; `--to svg` for sharp zooming |
| Title block or door schedule data | `extract.py plan.dwg -o out --what attributes` |
| Count blocks (fixtures, doors) | `extract.py plan.dwg --what blocks --stdout` |
| A folder or zip of drawings | pass the folder or zip; check `conversion-report.csv` |

## Reading the results

- Layout pages use the paper size saved in the drawing; the model page is fitted to A4 or Letter (or `--paper`).
- A note about "far-away stray objects" means a few objects sit far from the rest and would make the drawing tiny; they were left out of the view. `--all-extents` puts them back.
- "Units guessed" means the file doesn't say whether it is in mm or inches. It only matters for `--scale`; ask the user or pass `--units`.
- Objects listed under "Not drawn" or "skipped" are named by type, for example `IMAGE` (a picture kept in a separate file), `3DSOLID`, `REGION`, `XLINE`/`RAY` (infinite construction lines) or an external reference that isn't in the file.
- A DWG from release 12 or older (AC1009 and before) can't be read; ask the user to save it as DXF or a newer DWG. Damaged or cut-off files get a plain reason.

More detail: references/supported-formats.md (versions and what is drawn), references/options.md (every option with examples), references/troubleshooting.md (blank pages, tiny drawings, missing text, wrong scale).
