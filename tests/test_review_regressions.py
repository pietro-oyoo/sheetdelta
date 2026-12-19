"""Cases found by the independent code review before v0.1: malformed PDFs must never crash the tool,
hang it, or be reported as unchanged."""

import io
import re
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout

from sheetdelta.cli import main
from sheetdelta.compare import INCOMPLETE, UNCHANGED, compare, detect_id, DEFAULT_ID_PATTERN, DEFAULT_TITLEBLOCK
from sheetdelta.extract import PageContent, TextRun, load_pdf
from sheetdelta.pdfwriter import Canvas, Page, write_pdf
from sheetdelta.report import text_changes
from tests.helpers import TempDir, save, sheet


def run_main(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main([str(a) for a in argv])
    return code, out.getvalue(), err.getvalue()


def one(page: Page) -> PageContent:
    with TempDir() as d:
        return load_pdf(save(d, "x.pdf", [page]))[0]


class MalformedInputTest(unittest.TestCase):
    def test_bad_token_is_incomplete_not_unchanged(self):
        with TempDir() as d:
            a = save(d, "a.pdf", [Page(600, 400, Canvas().line(0, 0, 10, 10).raw("{"))])
            b = save(d, "b.pdf", [Page(600, 400, Canvas().line(0, 0, 20, 20).raw("{"))])
            (d / "m.csv").write_text("old,new\n#1,#1\n")
            code, out, _ = run_main("compare", a, b, "--map", d / "m.csv")
        self.assertEqual(code, 1)
        self.assertIn("Incomplete", out)
        self.assertIn("note (", out)

    def test_pages_that_used_to_crash(self):
        bad_pages = {
            "huge number": Page(600, 400, Canvas().raw("1" * 80 + " 0 m 10 10 l S")),
            "non-dict XObject": Page(600, 400, Canvas().raw("/X Do"), resources_extra=" /XObject 7"),
            "bad Rotate": Page(600, 400, Canvas().line(0, 0, 1, 1), dict_extra=" /Rotate /Foo"),
            "non-finite": Page(600, 400, Canvas().raw("1e30 0 0 1e30 0 0 cm " * 12).line(0, 0, 1, 1)),
        }
        for label, page in bad_pages.items():
            with self.subTest(label), TempDir() as d:
                p = save(d, "x.pdf", [page])
                code, _, err = run_main("compare", p, p)
                self.assertIn(code, (0, 1), err)
                self.assertNotIn("Traceback", err)

    def test_self_drawing_form_does_not_hang(self):
        page = Page(600, 400, Canvas().form("TB"), {"TB": Canvas().raw("/TB Do " * 6).line(0, 0, 1, 1)},
                    form_resources_extra=" /XObject << /TB {self} >>")
        start = time.monotonic()
        content = one(page)
        self.assertLess(time.monotonic() - start, 5)
        self.assertTrue(content.incomplete)
        self.assertTrue(any("cycle" in n for n in content.notes))

    def test_inverted_mediabox(self):
        page = sheet("A-101")
        page.mediabox_raw = f"[{page.width:g} {page.height:g} 0 0]"
        content = one(page)
        self.assertEqual((content.width, content.height), (page.width, page.height))
        self.assertEqual(detect_id(content, DEFAULT_TITLEBLOCK, re.compile(DEFAULT_ID_PATTERN)), ("A-101", "title block"))

    def test_map_not_utf8_and_output_over_input(self):
        with TempDir() as d:
            a = save(d, "a.pdf", [sheet("A-101")])
            (d / "m.csv").write_bytes(b"old,new\n\xff\xfe,A\n")
            self.assertEqual(run_main("compare", a, a, "--map", d / "m.csv")[0], 2)
            before = a.read_bytes()
            self.assertEqual(run_main("compare", a, a, "--html", a)[0], 2)
            self.assertEqual(a.read_bytes(), before)

    def test_non_ascii_digits_in_ids(self):
        with TempDir() as d:
            a = save(d, "a.pdf", [Page(600, 400, Canvas().text(500, 20, 20, "A-1\u00b2".encode("cp1252", "replace").decode("cp1252")))])
            self.assertIn(run_main("compare", a, a, "--id-pattern", r"A-\S+")[0], (0, 1))


class TextTest(unittest.TestCase):
    def test_id_split_into_pieces(self):
        c = Canvas().raw("BT /F1 24 Tf 710 60 Td (A-) Tj 30 0 Td (101) Tj ET")
        content = one(Page(1000, 700, c))
        self.assertEqual(detect_id(content, DEFAULT_TITLEBLOCK, re.compile(DEFAULT_ID_PATTERN))[0], "A-101")

    def test_text_state_follows_q_and_forms(self):
        c = Canvas().raw("BT /F1 8 Tf ET q BT /F1 40 Tf ET Q BT 10 10 Td (x) Tj ET").form("F")
        content = one(Page(600, 400, c, {"F": Canvas().raw("BT 100 100 Td (y) Tj ET")}))
        self.assertEqual({t.text: t.size for t in content.texts}, {"x": 8, "y": 8})


class ReportTest(unittest.TestCase):
    def test_unique_anchors(self):
        with TempDir() as d:
            a = save(d, "a.pdf", [sheet("NOID")])
            b = save(d, "b.pdf", [sheet("NOID", rev="B")])
            run_main("compare", a, b, "--html", d / "r.html")
            ids = re.findall(r'<details class="sheet" id="([^"]+)"', (d / "r.html").read_text())
        self.assertEqual(len(ids), 2)
        self.assertEqual(len(set(ids)), 2)

    def test_text_pairing_is_fast(self):
        old = PageContent(1, 3000, 3000, 0, texts=[TextRun(x * 10.0, y * 10.0, 5, f"T{x}-{y}") for x in range(100) for y in range(50)])
        new = PageContent(1, 3000, 3000, 0, texts=[TextRun(t.x + 1, t.y, t.size, t.text) for t in old.texts])
        cmp = compare([old], [new], tolerance=0.5, mapping=[("#1", "#1")])
        start = time.monotonic()
        pairs = text_changes(cmp.diffs[0])
        self.assertLess(time.monotonic() - start, 3)
        self.assertEqual(len(pairs), 5000)

    def test_unchanged_sheets_have_no_preview(self):
        with TempDir() as d:
            a = save(d, "a.pdf", [sheet("A-101")])
            run_main("compare", a, a, "--html", d / "r.html")
            self.assertNotIn("<svg", (d / "r.html").read_text())


if __name__ == "__main__":
    unittest.main()
