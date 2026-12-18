# Supported files and what gets drawn

## Files

| Input | Versions | Notes |
|---|---|---|
| DWG | R13 (AC1012), R14 (AC1014), 2000-2002 (AC1015), 2004-2006 (AC1018), 2007-2009 (AC1021), 2010-2012 (AC1024), 2013-2017 (AC1027), 2018 format (AC1032) | 2018 to 2026 programs still save the 2018 format |
| DXF | R12 and newer, ASCII or binary | text encoding taken from the file ($DWGCODEPAGE, UTF-8 for 2007+) |
| Not read | DWG R12 and older (AC1009, AC1006, ...), DWF/DWFx, DGN, password-protected DWG | the error says what to do (save as DXF or a newer DWG) |

Folders are searched recursively; .zip files are opened in place (macOS `__MACOSX` junk ignored). Files over 400 MB are refused.

## Drawn

- Lines, polylines (with widths and bulges), lightweight polylines, arcs, circles, ellipses, splines (control points and fit points), points, solids, traces, 3D faces, polyface and polygon meshes (as wireframe), multilines.
- Text and multiline text with alignment, rotation, width factor, mirrored text, MTEXT formatting codes removed, `%%c`, `%%d`, `%%p` symbols.
- Blocks (nested, scaled, mirrored, arrays), attributes (title blocks), dynamic block instances, tables.
- Dimensions (from their saved block, so they look as the CAD program drew them), leaders, multileaders with text or block content.
- Hatches: solid fills, gradient (as a light tint), pattern hatches with the real pattern lines.
- Wipeouts (masking areas) cover what lies beneath them.
- Paper layouts with their paper size, viewports (scale, twist, clipping, frozen layers per viewport), title blocks.
- Layer on/off, frozen, not-plotted and Defpoints layers are hidden like a plot; colors by layer, by block, true colors and transparency; line types (dashes) scaled by LTSCALE; line weights.

## Not drawn (reported by type)

- 3D solids, regions, bodies and surfaces (ACIS data), lights, cameras.
- Raster images and PDF/DWF/DGN underlays: they live in separate files. Their outline is drawn.
- External references (xrefs) whose drawing isn't inside the file.
- Infinite construction lines (XLINE, RAY), geometric tolerance frames, shapes from SHX shape files, proxy objects from add-on programs (Civil 3D, Architecture, Plant objects show only if the program saved a proxy graphic, which is not read).

## Fonts

All text is drawn with Helvetica (PDF), the viewer's sans-serif font (SVG) or a simple built-in line font (PNG). Text positions, heights, rotation and alignment follow the drawing, but the letter shapes of SHX and TrueType fonts are not reproduced. Characters outside the Western (Windows-1252) set appear as `?` in the PDF and are counted in a note; SVG keeps them.
