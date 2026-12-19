# SheetDelta v0.1 - Feature specification

## Problem statement
When a drawing set is reissued (Rev A -> Rev B), the recipient must find out which sheets really changed. Most reissued sheets only carry a new revision letter and date in the title block; a few have real drawing changes; some sheets are added, removed or renumbered, and the page order often changes. Checking this by eye is slow and error-prone, and generic PDF diff tools compare page 1 with page 1.

## Goals
1. Pair sheets across two revisions independently of page order, by sheet ID or by an explicit map.
2. For each pair, distinguish "drawing changed" from "title block only" from "unchanged".
3. List added and removed sheets explicitly, never guessing pairings by position.
4. Show the differences side by side in a self-contained HTML report.
5. Work offline; one pure-Python dependency (pypdf).

## Non-goals
- **Raster comparison** of scanned drawings (needs rendering and image registration; different product).
- **Style changes** (line weight, colour, line type, layers). Out of scope for v0.1, documented.
- **Editing or annotating PDFs.** SheetDelta is read-only.
- **CAD formats** (DWG/DXF). PDF is the exchange format for issued sets.

## User stories
- As a site engineer receiving Rev B, I want to know which sheets have drawing changes, so that I only re-check those.
- As a project coordinator, I want sheets whose only change is the title block to be labelled as such, so that I can file them without review.
- As a reviewer, I want added and removed sheets listed, so that nothing silently disappears from the set.
- As a user whose sheets were renumbered, I want to pair them with a simple map file, so that the comparison is still meaningful.
- Edge cases: sheets without a recognisable ID, the same ID on two pages, a different page size, the same content produced through different PDF structures (compression, form XObjects), small coordinate noise.

## Requirements
### P0 (must have)
| Requirement | Acceptance criteria |
|---|---|
| Extract painted lines (paths, rectangles, flattened curves), text runs (position, size, string) and image placements, honouring q/Q, cm, form XObjects and MediaBox origin | Identical content written uncompressed vs Flate + form XObject yields identical primitives (tested). |
| Sheet ID detection in a configurable title-block zone, largest text first, page fallback | Tested with distractor IDs in the drawing area and smaller references in the title block. |
| Explicit map `old,new` by ID or `#page`, with empty side for removed/added | Unknown IDs, out-of-range pages or a sheet used twice exit 2. |
| No guessing: missing or duplicate IDs are not auto-paired and produce warnings | Tested. |
| Tolerance-based element diff, direction-independent for lines | 0.3 pt shift is unchanged at 0.5 pt tolerance and changed at 0.1 pt. |
| Zone classification title block vs drawing; page-size change counts as drawing change | Tested. |
| HTML with side-by-side preview, highlighted removed/added elements, title-block zone outline, text change table; JSON; text summary | HTML escapes PDF text. |
| Exit codes 0/1/2; read-only; offline | Tested. A page that cannot be read completely is Incomplete (exit 1), never Unchanged. |
| Reproducible fictitious demo with reorder, title-block-only, drawing change, renumbering, add, remove | `sheetdelta demo` byte-identical to `samples/`. |

### P1
- `sheetdelta ids` to list detected IDs (done).
- Pairing of moved labels in the text-change table (done).

### P2
- Optional raster preview through an installed renderer; style-change detection; rotation-aware zones; per-layer comparison.

## Success metrics
- Leading: zero false "Title block only" verdicts in the test matrix; demo classification matches the ground truth for all five sheets.
- Lagging: feedback from real drawing sets on false positives caused by export noise (to tune default tolerance).

## Open questions
- (Users) Is the bottom-right default zone right for most title blocks used by adopters, or should presets (ISO, vertical strip) be offered?
- (Engineering) Default tolerance 0.5 pt: confirm on real CAD exports.

## Timeline
v0.1 delivered as a self-contained package; publication by the maintainer after independent verification.
