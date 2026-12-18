# Troubleshooting

| Symptom | Cause and fix |
|---|---|
| The model page is almost empty or the drawing is tiny | Objects far away from the rest. When a few points lie more than 20 times farther out than the main drawing, they are left out of the view and a note says how many; otherwise check the model size from `info.py` and use `--window`. |
| A layout page is blank | Its viewports show an empty part of the model, or the layout is unused. `convert.py --layout model` shows the model itself. Layouts with nothing on them are skipped automatically. |
| Lines missing | The layer is off, frozen, frozen in that viewport, not plotted, or Defpoints. `info.py --layers` lists them; `--include-nonplot` or `--layers` changes what is drawn. Objects listed as "not drawn" or "skipped" are types this tool can't draw. |
| Everything is too thin or too bold | `--lineweight-scale 2` or `0.5`. |
| White lines vanish | They print black in `--colors color` mode; use `--background black` to see original colors. |
| Text looks a little wider or narrower than in CAD | CAD fonts are replaced by Helvetica; positions and heights are right. |
| `?` in PDF text | Characters outside the Western set. Use `--to svg`, which keeps them. |
| "too old for this reader" | DWG release 12 or older. Open it in any CAD program or a free online viewer and save as DXF or a newer DWG. |
| "damaged drawing: the file ends early" | The file was cut off while copying, downloading or emailing. Get a fresh copy. |
| "not a DWG file" / "this is a PDF" | The file has the wrong extension. Check what it really is. |
| Wrong size with `--scale` | Units were guessed. Pass `--units mm`, `--units in` or `--units ft`. |
| Xref parts missing | External references are separate files. Ask for them, or for an "eTransmit"/bound copy of the drawing. |
| Picture missing, only a rectangle | Raster images are separate files referenced by the drawing. |
| Very large drawing is slow | PNG is drawn in pure Python; use PDF or SVG, a lower `--dpi`, or `--layout` to pick one sheet. |
