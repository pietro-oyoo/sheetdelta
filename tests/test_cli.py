import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from sheetdelta.cli import main
from tests.helpers import TempDir, save, sheet

ROOT = Path(__file__).resolve().parents[1]


class CliTest(unittest.TestCase):
    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main([str(a) for a in argv])
        return code, out.getvalue(), err.getvalue()

    def test_exit_codes_and_reports(self):
        with TempDir() as d:
            a = save(d, "a.pdf", [sheet("A-101")])
            b = save(d, "b.pdf", [sheet("A-101", rev="B")])
            self.assertEqual(self.run_main("compare", a, a)[0], 0)
            code, out, _ = self.run_main("compare", a, b, "--html", d / "r.html", "--json", d / "r.json")
            self.assertEqual(code, 1)
            self.assertIn("Title block only", out)
            data = json.loads((d / "r.json").read_text())
            self.assertEqual(data["sheets"][0]["text_changes"], [{"zone": "titleblock", "old": "A", "new": "B"}])
            self.assertEqual(len(data["inputs"]), 2)
            self.assertIn("<svg", (d / "r.html").read_text())

    def test_input_errors(self):
        with TempDir() as d:
            a = save(d, "a.pdf", [sheet("A-101")])
            (d / "bad.csv").write_text("x,y\n")
            (d / "junk.pdf").write_bytes(b"not a pdf")
            for argv in (("compare", a, d / "missing.pdf"), ("compare", a, d / "junk.pdf"),
                         ("compare", a, a, "--map", d / "bad.csv"), ("ids", d / "missing.pdf")):
                with self.subTest(argv=argv):
                    code, _, err = self.run_main(*argv)
                    self.assertEqual(code, 2)
                    self.assertIn("error", err)

    def test_argument_validation(self):
        with TempDir() as d:
            a = save(d, "a.pdf", [sheet("A-101")])
            for extra in (("--titleblock", "2,0,1,1"), ("--tolerance", "-1"), ("--id-pattern", "([")):
                with self.subTest(extra=extra), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    main(["compare", str(a), str(a), *extra])

    def test_ids(self):
        with TempDir() as d:
            a = save(d, "a.pdf", [sheet("A-101"), sheet("NOID")])
            code, out, _ = self.run_main("ids", a)
            self.assertEqual(code, 0)
            self.assertEqual(out.splitlines(), ["#1\tA-101\t(title block)", "#2\t-\t(none)"])

    def test_html_escapes_pdf_text(self):
        with TempDir() as d:
            a = save(d, "a.pdf", [sheet("A-101")])
            b = save(d, "b.pdf", [sheet("A-101", extra=lambda c: c.text(100, 100, 10, "<script>alert(1)</script>"))])
            self.run_main("compare", a, b, "--html", d / "r.html")
            page = (d / "r.html").read_text()
            self.assertNotIn("<script>", page)
            self.assertIn("&lt;script&gt;", page)

    def test_inputs_not_modified(self):
        with TempDir() as d:
            a = save(d, "a.pdf", [sheet("A-101")])
            b = save(d, "b.pdf", [sheet("A-102")])
            before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in d.iterdir()}
            self.run_main("compare", a, b)
            self.assertEqual(before, {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in d.iterdir()})


class DemoTest(unittest.TestCase):
    def test_demo_reproduces_committed_samples(self):
        with TempDir() as d:
            out = d / "demo"
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["demo", "--out", str(out)]), 0)
            produced = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
            committed = sorted(p.relative_to(ROOT / "samples").as_posix() for p in (ROOT / "samples").rglob("*") if p.is_file())
            self.assertEqual(produced, committed)
            for rel in produced:
                with self.subTest(file=rel):
                    self.assertEqual((out / rel).read_bytes(), (ROOT / "samples" / rel).read_bytes())

    def test_demo_expected_statuses(self):
        data = json.loads((ROOT / "samples" / "report-mapped.json").read_text())
        self.assertEqual({s["label"]: s["status"] for s in data["sheets"]}, {
            "A-101": "titleblock_only", "A-102": "drawing_changed", "A-201 -> A-210": "titleblock_only",
            "A-301": "removed", "A-401": "added"})

    def test_demo_refuses_non_empty_folder(self):
        with TempDir() as d:
            (d / "x").write_text("keep")
            with redirect_stderr(io.StringIO()):
                self.assertEqual(main(["demo", "--out", str(d)]), 2)


if __name__ == "__main__":
    unittest.main()
