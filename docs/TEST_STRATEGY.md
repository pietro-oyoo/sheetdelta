# SheetDelta - Test strategy

Run: `python -m unittest discover -s tests -t .` (needs `pypdf`; ReportLab optional for one cross-producer test; no network).

## Pyramid
| Layer | Files | What it covers |
|---|---|---|
| Unit - extraction | `test_extract.py` | Lines, rectangles, curve flattening, unpainted/clipping paths ignored, `cm` and form `/Matrix`, q/Q restore, text positions with Tm/Td/T*/TJ spacing, text inside forms reported once, Flate vs plain identical, MediaBox origin normalised, `/Rotate` noted, junk and encrypted PDFs refused, ToUnicode CMap parsing (bfchar, bfrange, arrays). |
| Unit - comparison | `test_compare.py` | Title-block zone parsing, ID detection priority, tolerance and direction-independent matching, duplicates, reordered identical sets, title-block-only vs drawing change, page size change, add/remove, warnings for missing/duplicate IDs, map pairing by ID, `#page` and empty side, map errors. |
| Integration (CLI) | `test_cli.py` | Exit codes 0/1/2, argument validation, `ids` output, JSON text-change pairing, HTML escaping of PDF text, inputs unchanged. |
| End-to-end | `test_cli.py::DemoTest` | Demo regenerates `samples/` byte for byte; the mapped report matches the ground truth for all five sheets. |
| Robustness / review regressions | `test_review_regressions.py` | Malformed content (bad tokens, huge numbers, non-dict resources, bad `/Rotate`, non-finite matrices) gives Incomplete or exit 2, never a traceback or Unchanged; self-drawing form stops on cycle detection; inverted MediaBox; ID split into pieces; text state through q/Q and forms; non-UTF-8 map exits 2; output over input refused; unique report anchors; text pairing of 5,000 runs under 3 s; no previews for unchanged sheets. |
| Cross-producer | `test_extract.py::ForeignProducerTest` | A PDF written by ReportLab (not by the internal writer) gives the expected text (with non-ASCII) and segments. |

## Business-critical cases
- A reissue that only changes the title block must not be reported as a drawing change, and a real drawing change must never be reported as title block only.
- Different PDF internals for identical content (compression, form XObjects) must not create differences.
- Sheets are never paired by page order.

## Compatibility
Suite run on Python 3.11 and 3.13, with pypdf 4.0.0 (declared minimum) and the latest pypdf available at build time; demo output identical in all combinations.

## Known gaps
- No corpus of real CAD exports (licensing/privacy): behaviour on complex real sets is untested; documented in the README limits.
- Only one performance check (text pairing); no timing test on very large real sheets.
- Inline images and Type 3 fonts are only covered by code review.
