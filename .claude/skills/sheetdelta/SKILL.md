---
name: sheetdelta
description: Compare two revisions of a PDF drawing set (tavole, sheets) sheet by sheet with SheetDelta, even if pages are reordered, and tell drawing changes apart from title-block-only changes (revision, date). Use when asked what changed between two drawing issues, which sheets were added or removed, or whether a reissued sheet only has a new revision stamp.
---

# SheetDelta

SheetDelta pairs sheets of two PDF sets by sheet ID (or an explicit map) and reports, per sheet: Drawing changed, Title block only, Added, Removed or Unchanged, with a side-by-side HTML preview.

## When to use

- Two issues of the same drawing set must be compared ("what changed from Rev A to Rev B?").
- Someone needs to know which reissued sheets really changed and which only got a new title block.
- Pages may be in a different order between the two files.

Not suitable for scanned drawings (raster only) or for detecting line-weight, colour or layer changes: say so if the user needs that.

## Steps

1. Get the two PDFs: the older revision first, the newer second. Do not edit them.
2. Check sheet IDs: `python -m sheetdelta ids old.pdf` and `python -m sheetdelta ids new.pdf`. If IDs are missing, duplicated or were renumbered, write a `map.csv` (`old,new`, values are IDs or `#page`) with the user's confirmation; never invent pairings.
3. If the title block is not in the bottom-right corner, set `--titleblock X0,Y0,X1,Y1` (page fractions from the lower-left corner) and confirm it in the report (dashed blue frame).
4. Run:
   ```bash
   python -m sheetdelta compare old.pdf new.pdf --html sheetdelta-report.html --json sheetdelta-report.json [--map map.csv]
   ```
5. Exit code `0` = no differences, `1` = differences or an Incomplete sheet, `2` = input error (read stderr). Write reports to new files, never over the input PDFs.
6. Report to the user: Incomplete sheets first (they were not compared reliably; quote the note), then sheets with drawing changes (with the text changes listed in the JSON), then title-block-only sheets, then added/removed sheets and any warnings. Point to the HTML report for the visual check.

## Rules

- The result is an aid to review, not a substitute for checking the drawings: say that a "Title block only" verdict does not cover colour, line weight or layer changes.
- Work offline; the PDFs never leave the machine.
- Do not change the tolerance to make differences disappear; explain why a different value is needed if you change it.

## Try it

```bash
python -m sheetdelta demo --out /tmp/sheetdelta-demo
```
