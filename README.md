# DWG to PDF Converter: Open DWG Files Without CAD Software, Convert DWG and DXF to PDF, SVG and PNG

An open-source **AI agent skill** that opens and converts `.dwg` and `.dxf` CAD drawings. Give your AI assistant a floor plan, site plan, survey or shop drawing and ask in plain words: open this DWG on my Mac, turn it into a PDF, print the A1 sheet in black and white, make a PNG I can text to the contractor, pull the title block into a spreadsheet.

A DWG is a compressed binary file that a chat assistant can't read, CAD programs are expensive, and uploading a client's drawings to an online converter isn't always an option. This skill gives your assistant **tested Python scripts** that run on your computer, read the real file and report exactly what was drawn and what wasn't.

Works with **Claude Code, Claude.ai, ChatGPT, OpenAI Codex, Cursor, GitHub Copilot, Gemini CLI** and any agent that supports the open [Agent Skills](https://agentskills.io) format. The scripts are plain Python 3.9+ with no dependencies, need no CAD program, and work offline.

**Guide and FAQ:** [lorchlabs.com/skills/dwg-to-pdf-converter](https://lorchlabs.com/skills/dwg-to-pdf-converter)

## What you get

One command (`convert.py "House Plan.dwg" -o converted`) writes **`House Plan.pdf`** with one page for the model and one for each paper layout (the printed sheets with title blocks and viewports), all vector lines and real text you can zoom into and search.

- `--to svg` and `--to png` write one SVG or PNG per sheet, for web pages, chats and slides.
- `--colors mono` prints black and white like a plotter; `--paper a1 --scale 1:100` prints the model to scale.
- `extract.py` puts all text, title block attributes, block counts and layers into CSV files for Excel or Google Sheets.
- A `conversion-report.csv` lists every file when you convert a whole folder or zip.

## Questions it answers

### How do I open a DWG file without AutoCAD?
Ask your assistant to open it, or run `convert.py plan.dwg -o out` and open the PDF. `info.py plan.dwg` first tells you what's inside: the DWG version, the sheets and paper sizes, layers, blocks and a text sample.

### How do I convert DWG to PDF?
`convert.py plan.dwg -o out`. Paper layouts keep the paper size saved in the drawing (A2, ARCH D, 24x36 and so on); the model is fitted to A4 or Letter unless you pick `--paper`. Add `--layout layouts` to get only the printed sheets.

### How do I open a DWG on a Mac or Chromebook?
The skill runs anywhere Python 3.9 runs. On a Mac the PDF opens in Preview; the PNG opens anywhere.

### How do I print a DWG to scale?
`convert.py plan.dwg -o out --layout model --paper a1 --scale 1:100`. If the drawing doesn't say whether it is in millimetres or inches, add `--units mm` or `--units in`. For 1/4" = 1'-0" use `--scale 1:48 --units in`.

### Can I convert DWG to JPG or PNG?
`convert.py plan.dwg -o out --to png --dpi 200` (or `--width 3000`). PNG text uses a simple built-in line font; for the sharpest result use PDF or SVG.

### How do I get title block or attribute data out of a DWG?
`extract.py plan.dwg -o out --what attributes` writes one row per block with its attribute values (sheet number, revision, drawn by, door tags) as columns. `--what all` adds all text, block counts and layers.

### Which DWG versions does it read?
DWG R13 and R14, 2000, 2004, 2007, 2010, 2013 and the 2018 format that 2018 to 2026 programs still save, plus ASCII and binary DXF. Not DWG R12 or older; the script says so and suggests saving as DXF.

### Is it safe? Do my drawings get uploaded?
No upload. The scripts run on your computer (or in your AI tool's sandbox) and make no network requests. The drawing is only read, never changed.

A free **DWG to PDF converter**, **DWG viewer**, **DXF to PDF converter** and **DWG to PNG** tool your AI assistant can run, with no upload and no CAD program.

## Example output

`info.py 07-cover-sheet-a.dwg` (a real BricsCAD sheet from the test files):

```text
## 07-cover-sheet-a.dwg
- Format: DWG AC1032 (R2018), text encoding cp1252
- Units: mm (drawing setting)
- Model: 62 objects, size 594 x 420 mm
  - LWPOLYLINE 30, TEXT 24, INSERT 4, MTEXT 2, HATCH 2
- Layouts (paper sheets): DIN-A2 (A2, 594x420 mm, 2 viewport(s), 2 objects)
- Layers: 49; off or frozen: GA-Deckblatt, GA-Konstruktionslinie, ...
- Blocks: 4
- Text objects: 146
```

## Install

### Claude Code

```text
/plugin marketplace add LorchZachery/dwg-to-pdf-converter
/plugin install dwg-to-pdf-converter@dwg-to-pdf-converter
```

### Codex, Cursor, GitHub Copilot, Gemini CLI and other agents

```bash
npx skills add LorchZachery/dwg-to-pdf-converter
```

This uses the open-source [`skills`](https://github.com/vercel-labs/skills) installer (needs Node.js) and asks which agents to install for.

### Claude.ai and the Claude desktop app

1. Download `dwg-to-pdf-converter.zip` from this repo's [Releases](https://github.com/LorchZachery/dwg-to-pdf-converter/releases) page.
2. In Claude, open **Customize > Skills** (on some plans and versions this is under **Settings**), choose **Add**, then **Upload skill**, and select the zip.
3. Turn the skill on. Skills need code execution enabled; on Team and Enterprise plans an admin may need to allow uploads.

### ChatGPT

1. Download `dwg-to-pdf-converter.zip` from [Releases](https://github.com/LorchZachery/dwg-to-pdf-converter/releases).
2. In ChatGPT, open **Skills** (at the time of writing: **Plugins** in the sidebar, then the **Skills** tab), choose **Add**, then **Upload from your computer**.
3. Skills in ChatGPT are currently available on Business, Enterprise, Healthcare and Edu workspaces, and a workspace admin may need to enable skill uploads. Menu names change; check OpenAI's help center if yours differ.

### Remote MCP server: ChatGPT, Claude and other apps, nothing to install

The same scripts also run as a free remote MCP server. No account, no sign-in:

```text
https://dwg-mcp.lorchlabs.com/mcp
```

- **ChatGPT**: open **Plugins**, choose **+**, then **Add custom MCP server**, paste the URL and pick **No authentication**.
- **Claude**: **Customize > Connectors > Add custom connector**, paste the URL, choose **No sign-in**.
- **Claude Code**: `claude mcp add --transport http dwg-to-pdf-converter https://dwg-mcp.lorchlabs.com/mcp`
- **Codex**: `codex mcp add dwg-to-pdf-converter --url https://dwg-mcp.lorchlabs.com/mcp`

Files are processed in memory and deleted when the tool finishes. Setup for VS Code, Cursor and other clients: [lorchlabs.com/mcp](https://lorchlabs.com/mcp).

### Manual install

Copy the `skills/dwg-to-pdf-converter` folder into your agent's skills folder (for example `~/.claude/skills/` for Claude Code).

## How to use it

Point to your file and just ask, for example:

- "My architect sent a .dwg and I'm on a Mac. What's in it?"
- "Convert this DWG to PDF, just the printed sheets, black and white."
- "Print the site plan at 1:200 on A1."
- "Make a PNG of the floor plan I can send by text."
- "Put the title block info from every drawing in this folder into a spreadsheet."

## The scripts

All in `skills/dwg-to-pdf-converter/scripts/`, Python 3.9+ standard library only, each with `--help`, a Markdown report by default and `--json`:

| Script | What it does |
|---|---|
| `info.py` | Inspect drawings: version, units, layouts and paper sizes, layers, blocks, xrefs, object counts, text sample, what can't be drawn; saves the stored thumbnail with `--preview` |
| `convert.py` | DWG or DXF to PDF, SVG and PNG: all sheets or chosen ones, paper size, scale, color or black and white, layers, area |
| `extract.py` | Text, block attributes, block counts and layers to CSV and JSON |

Inputs: `.dwg` and `.dxf` files, folders and `.zip` files. The files are only read, never changed, and `convert.py` won't overwrite earlier results unless you pass `--overwrite`.

Run the tests with `python3 -m unittest discover -s tests`. They use real drawings from the ACadSharp and ezdxf projects and real BricsCAD sheets (see `tests/fixtures/README.md`), compare the same drawing saved in different DWG versions, and check damaged files, wrong file types and every output format.

## FAQ

**Does the PDF look exactly like the CAD program?**
Very close for 2D drawings: lines, arcs, splines, hatches, dimensions, blocks, tables, multileaders, layouts, viewports, colors, line types and line weights. Text is placed and sized as in the drawing, but CAD fonts (SHX and TrueType) are shown in Helvetica. 3D solids, regions, external reference files, raster pictures and PDF underlays aren't drawn; the report lists them.

**What about xrefs and images?**
They are separate files that the drawing points to. The report names them so you can ask for them, or for a bound ("eTransmit") copy.

**Can it save back to DWG?**
No. It reads DWG and DXF and writes PDF, SVG, PNG and CSV.

**Does it change my files?**
No. Everything is written to a new output folder.

**How does it read DWG without AutoCAD?**
With its own DWG reader written from the Open Design Alliance's public DWG specification, using the MIT-licensed ACadSharp library as a reference (see [NOTICE.md](NOTICE.md)). AutoCAD is a trademark of Autodesk; this project isn't affiliated with Autodesk.

## License

[MIT](LICENSE)

More free skills from Lorch Labs: [PUB file converter (open Publisher files without Publisher)](https://github.com/LorchZachery/pub-file-converter) · [MSG file viewer (open .msg, PST and OLM without Outlook)](https://github.com/LorchZachery/msg-file-viewer) · [MBOX viewer (Gmail Takeout, convert MBOX to PDF)](https://github.com/LorchZachery/mbox-viewer) · [CSV to ICS converter](https://github.com/LorchZachery/csv-to-ics-converter) · [Wrapped for any app](https://github.com/LorchZachery/wrapped-anything) · [Photo date fixer (Google Takeout photo dates)](https://github.com/LorchZachery/photo-date-fixer) · [VCF contacts converter (CSV to VCF, merge duplicates)](https://github.com/LorchZachery/vcf-contacts-converter) · [Spotify all-time stats](https://github.com/LorchZachery/spotify-all-time-stats) · [GPX file fixer (merge, convert, reduce points)](https://github.com/LorchZachery/gpx-file-fixer) · [Printable topo map (GPX to PDF map)](https://github.com/LorchZachery/printable-topo-map) · [Backcountry trip planner (hiking time calculator)](https://github.com/LorchZachery/backcountry-trip-planner) · [App store age verification (Texas SB 2420, California AB 1043)](https://github.com/LorchZachery/app-store-age-verification) · [App business review (legal review and launch checklist)](https://github.com/LorchZachery/app-business-review) · [Android developer verification (package name and signing key)](https://github.com/LorchZachery/android-developer-verification)

<sub>Made by Lorch Labs LLC · [lorchlabs.com](https://lorchlabs.com) · [admin@lorchlabs.com](mailto:admin@lorchlabs.com)</sub>
