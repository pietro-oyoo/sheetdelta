# SheetDelta

SheetDelta compares two revisions of a PDF drawing set **sheet by sheet**, even when the pages are in a different order, and tells you for every sheet whether **the drawing changed** or **only the title block changed** (revision letter, date). Sheets that appear or disappear between revisions are listed as added or removed.

It reads the vector content of the PDFs (lines, text, image placements), pairs sheets by the sheet ID printed in the title block or by an explicit map, and writes a side-by-side HTML report with the differences highlighted. It works offline and never modifies the PDFs.

## Quick start

```bash
pip install "pypdf>=4.0"
python -m sheetdelta demo --out sheetdelta-demo
```

This builds two fictitious A3 drawing sets (`old.pdf`, `new.pdf`, pages in a different order) and compares them twice. Open `sheetdelta-demo/report-mapped.html`. The same files are committed under [`samples/`](samples/).

| Sheet | What happened in the demo | Reported as |
|---|---|---|
| A-101 | revision A → B and new date, drawing untouched | Title block only |
| A-102 | internal wall moved, room areas updated, revision B | Drawing changed |
| A-201 | renumbered A-210, drawing untouched | Removed + Added without a map; Title block only with `map.csv` |
| A-301 | dropped from the set | Removed |
| A-401 | new sheet | Added |

Compare your own sets:

```bash
python -m sheetdelta compare old.pdf new.pdf --html sheetdelta-report.html
```

Requires Python 3.11+ and `pypdf`. Optional install: `pip install .` gives a `sheetdelta` command.

## How sheets are paired

1. **Explicit map** (`--map map.csv`), applied first. A CSV with the header `old,new`; each value is a sheet ID or `#<page number>`. Leave one side empty to declare a sheet removed or added.
   ```csv
   old,new
   A-201,A-210
   #7,#2
   A-305,
   ```
2. **Sheet ID** for everything else. The ID is the match of `--id-pattern` (default: `A-101`, `ST02`, `E3.01` style) in the title-block zone, preferring the largest text; if the title block has no match, the whole page is searched.
3. Nothing is guessed. A sheet with no ID, or an ID that appears on more than one page, is not paired automatically: it is reported as added/removed with a warning telling you to use a map. Page order is never used for pairing.

`python -m sheetdelta ids drawings.pdf` lists the ID found on every page, which is the quickest way to write a map.

## How changes are classified

Each page is reduced to painted line segments (curves flattened), text runs (string + position) and image placements (position + digest of the image data). Elements present in only one revision are differences; coordinates within `--tolerance` (default 0.5 pt) count as equal, and the direction a line was drawn in does not matter.

A difference belongs to the **title block** if its anchor point (line midpoint, text origin, image centre) lies inside the title-block zone, otherwise to the **drawing**. The zone is given as page fractions from the lower-left corner with `--titleblock X0,Y0,X1,Y1` (default `0.62,0,1,0.26`, a bottom-right block). It is drawn as a dashed blue frame in the report: check it once for your title-block layout.

| Status | Meaning |
|---|---|
| Incomplete | the page could not be read completely (malformed content, unsupported object, processing limit): the comparison is not reliable and the report says why |
| Drawing changed | at least one difference outside the title block, or a different page size |
| Title block only | differences only inside the title-block zone |
| Added / Removed | sheet only in the new / old set |
| Unchanged | no difference above the tolerance |

The HTML report shows old and new side by side for every sheet with differences; unchanged sheets are listed without previews to keep the file small.

Exit codes: `0` no differences, `1` differences found or at least one sheet incomplete, `2` input error (unreadable or encrypted PDF, bad or non-UTF-8 map, missing file, output path equal to an input). Output files must differ from the input PDFs and the map, and their folder must exist.

## Limits (v0.1)

- **Vector PDFs only.** Scanned sheets are single images: SheetDelta sees that the image changed, not what changed in it.
- Raster images are compared by placement and data digest, not pixel by pixel; a re-encoded but identical image counts as changed.
- Text is compared by position and string. Font, colour, line weight, line type, fill colour and hatching style changes are **not** detected; neither are changes hidden by clipping or layer (OCG) visibility.
- Curves are flattened into 8 segments; counts in the report are numbers of differing elements, not of drawing objects.
- Page `/Rotate` is ignored (noted in the report): the title-block zone applies to the unrotated page.
- Text extraction decodes `ToUnicode` maps and single-byte fonts (Windows-1252). Composite fonts without a `ToUnicode` map show as `?`-like replacement characters; Type 3 fonts and text drawn as outlines are not read as text.
- Elements are matched greedily within the tolerance: in very dense areas (many near-identical lines closer than the tolerance) the count of differing elements can be off by a few, not the status of the sheet.
- The default ID pattern can also match project or item codes that look like sheet IDs (for example `P-2026` or `DN100`) when they are larger than the sheet number in the title block. Check `sheetdelta ids` once and set `--id-pattern` for your naming. A set without readable IDs gives only added/removed sheets (exit 1) until you write a map.
- Malformed or hostile PDFs are processed with an operation budget and form-cycle detection; a page that hits a limit is reported as Incomplete, never as Unchanged.
- If the CAD export moves everything by more than the tolerance (different origin or scale), the whole sheet shows as changed.
- The HTML preview is drawn from the extracted elements, not a faithful print. Very large sheets (over 40,000 unchanged lines) are previewed partially; the comparison itself is complete.
- Encrypted PDFs are refused.

## Development

```bash
python -m unittest discover -s tests -t .
```

The demo test regenerates the samples and compares them byte for byte with `samples/`. One test uses ReportLab to produce a PDF with another library and is skipped if ReportLab is not installed. Design notes are in [`docs/`](docs/).

## Use with Claude Code

`.claude/skills/sheetdelta/SKILL.md` tells Claude Code when and how to run SheetDelta.

## License

MIT, © 2026 Studio OYOO. See [LICENSE](LICENSE). Depends on [pypdf](https://pypi.org/project/pypdf/) (BSD-3-Clause).
