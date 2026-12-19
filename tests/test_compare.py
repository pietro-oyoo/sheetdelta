import re
import unittest

from sheetdelta.compare import (ADDED, DEFAULT_ID_PATTERN, DEFAULT_TITLEBLOCK, DRAWING_CHANGED, REMOVED, TITLEBLOCK_ONLY,
                                UNCHANGED, MapError, build_sheets, compare, detect_id, diff_elements, load_map,
                                parse_region)
from sheetdelta.extract import PageContent, Segment, TextRun, load_pdf
from tests.helpers import TempDir, save, sheet

PAT = re.compile(DEFAULT_ID_PATTERN)


def pages(*sheets, compress=False):
    with TempDir() as d:
        return load_pdf(save(d, "s.pdf", list(sheets), compress))


def statuses(cmp):
    return {d.label: d.status for d in cmp.diffs}


class RegionAndIdTest(unittest.TestCase):
    def test_parse_region(self):
        self.assertEqual(parse_region("0.5,0,1,0.3"), (0.5, 0, 1, 0.3))
        for bad in ("1,2,3", "0.5,0,0.4,1", "a,b,c,d", "0,0,1.2,1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_region(bad)

    def test_id_prefers_title_block_and_largest_text(self):
        page = PageContent(1, 1000, 700, 0, texts=[
            TextRun(100, 600, 30, "SEE B-900"),        # big, but in the drawing area
            TextRun(710, 100, 10, "REF A-100"),        # title block, small
            TextRun(710, 60, 24, "A-101"),             # title block, largest
        ])
        self.assertEqual(detect_id(page, DEFAULT_TITLEBLOCK, PAT), ("A-101", "title block"))

    def test_id_falls_back_to_page_then_none(self):
        page = PageContent(1, 1000, 700, 0, texts=[TextRun(100, 600, 12, "Sheet E3.01")])
        self.assertEqual(detect_id(page, DEFAULT_TITLEBLOCK, PAT), ("E3.01", "page"))
        self.assertEqual(detect_id(PageContent(1, 1000, 700, 0), DEFAULT_TITLEBLOCK, PAT), (None, "none"))


class DiffElementsTest(unittest.TestCase):
    def test_tolerance_and_direction(self):
        old = [Segment(0, 0, 100, 0), Segment(10, 10, 20, 20)]
        new = [Segment(100.3, 0.2, 0, 0), Segment(10, 10, 21.2, 20)]
        gone, came = diff_elements(old, new, 0.5)
        self.assertEqual(gone, [Segment(10, 10, 20, 20)])
        self.assertEqual(came, [Segment(10, 10, 21.2, 20)])

    def test_zero_tolerance_is_exact_to_hundredths(self):
        gone, came = diff_elements([Segment(0, 0, 1, 1)], [Segment(0, 0, 1, 1.3)], 0)
        self.assertEqual((len(gone), len(came)), (1, 1))

    def test_duplicates_counted(self):
        gone, came = diff_elements([Segment(0, 0, 1, 1)] * 2, [Segment(0, 0, 1, 1)], 0.5)
        self.assertEqual((len(gone), len(came)), (1, 0))

    def test_text_needs_same_string(self):
        gone, came = diff_elements([TextRun(1, 1, 10, "Rev A")], [TextRun(1.1, 1, 10, "Rev B")], 0.5)
        self.assertEqual((len(gone), len(came)), (1, 1))


class CompareTest(unittest.TestCase):
    def test_reordered_identical_set_is_unchanged(self):
        old = pages(sheet("A-101"), sheet("A-102"))
        new = pages(sheet("A-102", tb_form=True), sheet("A-101", tb_form=True), compress=True)
        cmp = compare(old, new)
        self.assertEqual(statuses(cmp), {"A-101": UNCHANGED, "A-102": UNCHANGED})
        self.assertTrue(cmp.identical)

    def test_titleblock_only_vs_drawing(self):
        old = pages(sheet("A-101"), sheet("A-102"))
        new = pages(sheet("A-101", rev="B"), sheet("A-102", rev="B", extra=lambda c: c.line(400, 400, 500, 400)))
        cmp = compare(old, new)
        self.assertEqual(statuses(cmp), {"A-101": TITLEBLOCK_ONLY, "A-102": DRAWING_CHANGED})
        a102 = [d for d in cmp.diffs if d.label == "A-102"][0]
        self.assertEqual((a102.count("drawing"), a102.count("titleblock")), (1, 2))

    def test_added_removed(self):
        cmp = compare(pages(sheet("A-101"), sheet("A-301")), pages(sheet("A-101"), sheet("A-401")))
        self.assertEqual(statuses(cmp), {"A-101": UNCHANGED, "A-301": REMOVED, "A-401": ADDED})
        self.assertFalse(cmp.identical)

    def test_page_size_change_is_a_drawing_change(self):
        cmp = compare(pages(sheet("A-101")), pages(sheet("A-101", w=1100)))
        self.assertEqual(statuses(cmp)["A-101"], DRAWING_CHANGED)

    def test_small_shift_within_tolerance(self):
        shifted = sheet("A-101")
        shifted.canvas.ops.insert(0, "1 0 0 1 0.3 0 cm")
        self.assertEqual(statuses(compare(pages(sheet("A-101")), pages(shifted))), {"A-101": UNCHANGED})
        self.assertEqual(statuses(compare(pages(sheet("A-101")), pages(shifted), tolerance=0.1))["A-101"], DRAWING_CHANGED)

    def test_duplicate_and_missing_ids_are_not_guessed(self):
        old = pages(sheet("A-101"), sheet("A-101", rev="B"), sheet("NOID"))
        new = pages(sheet("A-101"), sheet("NOID"))
        # "NOID" has no digits, so these sheets carry no ID at all
        cmp = compare(old, new)
        self.assertTrue(any("appears on 2 pages" in w for w in cmp.warnings))
        self.assertTrue(any("no sheet ID found" in w for w in cmp.warnings))
        self.assertEqual(sum(1 for d in cmp.diffs if d.status in (ADDED, REMOVED)), 5)

    def test_map_pairs_by_id_page_and_marks_removed(self):
        old = pages(sheet("A-201"), sheet("A-301"), sheet("NOID"))
        new = pages(sheet("A-210"), sheet("NOID"))
        cmp = compare(old, new, mapping=[("A-201", "A-210"), ("#3", "#2"), ("A-301", "")])
        result = {(d.label, d.how): d.status for d in cmp.diffs}
        self.assertEqual(result[("A-201 -> A-210", "map")], TITLEBLOCK_ONLY)
        self.assertEqual(result[("page 3 -> page 2", "map")], UNCHANGED)
        self.assertEqual(result[("A-301", "-")], REMOVED)
        self.assertEqual(cmp.warnings, [])

    def test_map_errors(self):
        old, new = pages(sheet("A-201")), pages(sheet("A-210"))
        for mapping in ([("A-999", "A-210")], [("#5", "A-210")], [("#x", "A-210")],
                        [("A-201", "A-210"), ("A-201", "")]):
            with self.subTest(mapping=mapping), self.assertRaises(MapError):
                compare(old, new, mapping=mapping)


class LoadMapTest(unittest.TestCase):
    def test_load(self):
        with TempDir() as d:
            p = d / "m.csv"
            p.write_text("\ufeffold,new\nA-201,A-210\n\n#3,\n", encoding="utf-8")
            self.assertEqual(load_map(p), [("A-201", "A-210"), ("#3", "")])
            p.write_text("from,to\nA,B\n", encoding="utf-8")
            with self.assertRaises(MapError):
                load_map(p)
        with self.assertRaises(MapError):
            load_map("/nonexistent/map.csv")


if __name__ == "__main__":
    unittest.main()
