# convert.py options with examples

| Option | Default | What it does |
|---|---|---|
| `-o FOLDER` | required | where to write; created if needed |
| `--to pdf,svg,png` or `all` | `pdf` | output formats; PDF has every page, SVG and PNG one file per page |
| `--layout` | `all` | `all` = model + every layout with something on it; `model`; `layouts`; or names, comma separated (`--layout "A-101,A-102"`) |
| `--paper` | `auto` | layouts use their saved paper; the model fits A4 (metric drawings) or Letter. Also `a0`-`a5`, `letter`, `legal`, `tabloid`, `ledger`, `ansi-a`-`ansi-e`, `arch-a`-`arch-e1`, `420x297mm`, `24x36in`, or `fit` (page sized to the drawing) |
| `--orientation` | `auto` | `landscape` or `portrait` for model pages |
| `--margin MM` | `10` | margin around model pages |
| `--scale 1:100` | none | print the model at this scale (needs units); if it doesn't fit, it is shrunk and a note says so |
| `--units mm/cm/m/in/ft` | from file | drawing units for `--scale` when the file doesn't say |
| `--colors color/mono/gray` | `color` | `color` prints white and very pale lines dark; `mono` is all black like a plot |
| `--background white/black` | `white` | black looks like the CAD screen |
| `--layers A,B` | all | only these layers |
| `--hide-layers A,B` | none | leave these layers out |
| `--include-nonplot` | off | also draw layers marked not to plot |
| `--no-linetypes` | off | dashed lines drawn solid |
| `--lineweight-scale N` | `1` | thicker (2) or thinner (0.5) lines |
| `--window x1,y1,x2,y2` | none | show only this model area (drawing units; get numbers from `info.py` model extents) |
| `--all-extents` | off | don't trim far-away stray objects from the model view |
| `--dpi N` / `--width PX` | `150` | PNG resolution |
| `--overwrite` | off | replace earlier results |
| `--json` | off | JSON summary |

## Recipes

```bash
python3 scripts/convert.py plan.dwg -o out                                   # PDF, all sheets
python3 scripts/convert.py plan.dwg -o out --layout layouts --colors mono    # plot-style sheets
python3 scripts/convert.py plan.dwg -o out --layout model --paper arch-d --scale 1:48 --units in
python3 scripts/convert.py plan.dwg -o out --to png --width 3000 --layout model
python3 scripts/convert.py drawings.zip -o out --to pdf,svg
python3 scripts/info.py plan.dwg --layers --blocks
python3 scripts/extract.py plan.dwg -o out --what all
```

Architectural scales in inches: 1/4" = 1'-0" is `--scale 1:48 --units in`; 1/8" = 1'-0" is `1:96`. Engineering 1" = 20' is `1:240` with `--units in`.
