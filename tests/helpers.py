import tempfile
from pathlib import Path

from sheetdelta.pdfwriter import Canvas, Page, write_pdf

W, H = 1000.0, 700.0


def sheet(sheet_id, rev="A", extra=None, tb_form=False, origin=(0, 0), rotate=0, w=W, h=H):
    """A small synthetic sheet: frame, a box in the drawing area, title block bottom-right."""
    c = Canvas()
    if origin != (0, 0):
        c.raw(f"1 0 0 1 {origin[0]} {origin[1]} cm")
    c.rect(10, 10, w - 20, h - 20).rect(100, 300, 200, 150).text(120, 470, 12, "ROOM")
    if extra:
        extra(c)
    tb = Canvas()
    if origin != (0, 0):
        tb.raw(f"1 0 0 1 {origin[0]} {origin[1]} cm")
    tb.rect(700, 10, 290, 140).text(710, 60, 24, sheet_id).text(900, 60, 12, rev)
    if tb_form:
        c.form("TB")
        return Page(w, h, c, {"TB": tb}, origin=origin, rotate=rotate)
    c.ops.extend(tb.ops[1:] if origin != (0, 0) else tb.ops)
    return Page(w, h, c, origin=origin, rotate=rotate)


class TempDir:
    def __enter__(self):
        self._td = tempfile.TemporaryDirectory()
        return Path(self._td.name)

    def __exit__(self, *exc):
        self._td.cleanup()


def save(d: Path, name: str, pages, compress=False) -> Path:
    p = d / name
    p.write_bytes(write_pdf(pages, compress=compress))
    return p
