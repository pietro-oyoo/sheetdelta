import io
import unittest

from sheetdelta.extract import ExtractError, load_pdf
from sheetdelta.fonts import FontDecoder, parse_cmap
from sheetdelta.pdfwriter import Canvas, Page, write_pdf
from tests.helpers import TempDir, save, sheet


def one(canvas, forms=None, compress=False, **kw):
    with TempDir() as d:
        return load_pdf(save(d, "t.pdf", [Page(600, 400, canvas, forms or {}, **kw)], compress))[0]


class ExtractTest(unittest.TestCase):
    def test_lines_rect_curve(self):
        page = one(Canvas().line(0, 0, 10, 0).rect(10, 10, 5, 5).arc(50, 50, 10))
        self.assertEqual(len(page.segments), 1 + 4 + 8)  # a curve is flattened into 8 segments

    def test_unpainted_and_degenerate_paths_ignored(self):
        page = one(Canvas().raw("0 0 m 10 10 l n").raw("5 5 m 5 5 l S").raw("0 0 100 100 re W n"))
        self.assertEqual(page.segments, [])

    def test_transform_and_form_matrix(self):
        form = Canvas().line(0, 0, 10, 0)
        page = one(Canvas().raw("q 2 0 0 2 100 50 cm").form("F").raw("Q").line(1, 1, 2, 2), {"F": form})
        self.assertEqual((page.segments[0].x1, page.segments[0].y1, page.segments[0].x2), (100, 50, 120))
        self.assertEqual((page.segments[1].x1, page.segments[1].y1), (1, 1))  # Q restored the matrix

    def test_text_positions_size_and_tj_spacing(self):
        c = Canvas().text(10, 20, 12, "A-101 (x)").raw("BT /F1 10 Tf 2 0 0 2 50 60 Tm [(Sca) -20 (le) -400 (1:50)] TJ ET")
        texts = one(c).texts
        self.assertEqual((texts[0].x, texts[0].y, texts[0].size, texts[0].text), (10, 20, 12, "A-101 (x)"))
        self.assertEqual((texts[1].x, texts[1].y, texts[1].size, texts[1].text), (50, 60, 20, "Scale 1:50"))

    def test_text_in_form_reported_once(self):
        page = one(Canvas().form("F").text(1, 1, 8, "after"), {"F": Canvas().text(300, 20, 8, "Rev B")})
        self.assertEqual([t.text for t in page.texts], ["Rev B", "after"])

    def test_td_and_tstar(self):
        texts = one(Canvas().raw("BT /F1 10 Tf 12 TL 100 100 Td (one) Tj T* (two) Tj 0 -30 Td (three) Tj ET")).texts
        self.assertEqual([(t.text, t.y) for t in texts], [("one", 100), ("two", 88), ("three", 58)])

    def test_flate_gives_same_result(self):
        c = Canvas().rect(1, 2, 3, 4).text(5, 6, 7, "x")
        a, b = one(c), one(c, compress=True)
        self.assertEqual((a.segments, a.texts), (b.segments, b.texts))

    def test_mediabox_origin_is_normalised(self):
        with TempDir() as d:
            plain = load_pdf(save(d, "a.pdf", [sheet("A-1")]))[0]
            shifted = load_pdf(save(d, "b.pdf", [sheet("A-1", origin=(150, 80))]))[0]
        self.assertEqual(sorted(map(tuple, (vars(s).values() for s in plain.segments))),
                         sorted(map(tuple, (vars(s).values() for s in shifted.segments))))
        self.assertEqual(plain.texts, shifted.texts)

    def test_rotation_noted(self):
        page = one(Canvas().line(0, 0, 1, 1), rotate=90)
        self.assertEqual(page.rotation, 90)
        self.assertTrue(any("Rotate" in n for n in page.notes))

    def test_not_a_pdf_and_encrypted(self):
        with TempDir() as d:
            junk = d / "junk.pdf"
            junk.write_bytes(b"hello")
            with self.assertRaises(ExtractError):
                load_pdf(junk)
            from pypdf import PdfReader, PdfWriter
            writer = PdfWriter(clone_from=PdfReader(io.BytesIO(write_pdf([Page(100, 100, Canvas().line(0, 0, 1, 1))]))))
            writer.encrypt("secret")
            enc = d / "enc.pdf"
            with open(enc, "wb") as fh:
                writer.write(fh)
            with self.assertRaises(ExtractError):
                load_pdf(enc)


class FontTest(unittest.TestCase):
    CMAP = b"""
    begincmap 1 begincodespacerange <0000> <FFFF> endcodespacerange
    2 beginbfchar <0003> <0020> <0024> <0041> endbfchar
    2 beginbfrange <0010> <0012> <0030> <0020> <0021> [<00E8> <20AC>] endbfrange
    endcmap"""

    def test_parse_cmap(self):
        mapping, lengths = parse_cmap(self.CMAP)
        self.assertEqual(lengths, {2})
        self.assertEqual(mapping[b"\x00\x24"], "A")
        self.assertEqual(mapping[b"\x00\x11"], "1")
        self.assertEqual(mapping[b"\x00\x21"], "\u20ac")

    def test_decoder(self):
        dec = FontDecoder(None)
        self.assertEqual(dec.decode(b"Caf\xe9"), "Café")
        dec.mapping, _ = parse_cmap(self.CMAP)
        dec.width = 2
        self.assertEqual(dec.decode(b"\x00\x24\x00\x03\x00\x10\x00\x20"), "A 0è")


class ForeignProducerTest(unittest.TestCase):
    """PDFs written by another library (ReportLab) must give the same primitives."""

    def test_reportlab(self):
        try:
            from reportlab.pdfgen import canvas as rl
        except ImportError:
            self.skipTest("reportlab not installed (optional, test only)")
        with TempDir() as d:
            path = d / "rl.pdf"
            c = rl.Canvas(str(path), pageSize=(600, 400), invariant=1)
            c.line(10, 20, 110, 20)
            c.rect(200, 100, 50, 40)
            c.setFont("Helvetica", 14)
            c.drawString(300, 300, "A-205 città")
            c.showPage()
            c.save()
            page = load_pdf(path)[0]
        self.assertIn(("A-205 città", 300.0, 300.0), [(t.text, t.x, t.y) for t in page.texts])
        self.assertEqual(len(page.segments), 5)


if __name__ == "__main__":
    unittest.main()
