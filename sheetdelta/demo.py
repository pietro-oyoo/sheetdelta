"""Fictitious drawing sets for the SheetDelta demo. Deterministic, no network.

Old set (pages): A-101, A-102, A-201, A-301
New set (pages): A-210, A-101, A-401, A-102
  A-101  title block only (revision A -> B, new date)
  A-102  drawing changed (internal wall moved, room areas updated) + revision B
  A-201  renumbered to A-210 in the new set, drawing unchanged (pair it with map.csv)
  A-301  removed;  A-401  added
The new set is Flate-compressed and draws its title block through a form
XObject, so the demo also shows that different PDF internals with the same
visible content do not count as changes.
"""

from __future__ import annotations

import io
import os
from pathlib import Path

from .pdfwriter import Canvas, Page, write_pdf

W, H = 1190.55, 841.89  # A3 landscape, points
DEMO_EPOCH = "1765843200"
PROJECT = "Demo Residence - fictitious project"


def title_block(c: Canvas, sheet_id: str, title: str, rev: str, date: str) -> Canvas:
    x0, y0, x1, y1 = 790, 20, W - 20, 190
    c.width(1.2).rect(x0, y0, x1 - x0, y1 - y0).width(0.6)
    c.line(x0, 150, x1, 150).line(x0, 110, x1, 110).line(x0, 65, x1, 65).line(1020, 20, 1020, 110)
    c.text(x0 + 10, 165, 11, PROJECT)
    c.text(x0 + 10, 125, 14, title)
    c.text(x0 + 10, 92, 8, "SHEET")
    c.text(x0 + 10, 72, 24, sheet_id)
    c.text(1030, 92, 8, "REVISION")
    c.text(1030, 74, 16, rev)
    c.text(x0 + 10, 47, 8, "DATE")
    c.text(x0 + 10, 30, 11, date)
    c.text(1030, 47, 8, "SCALE")
    c.text(1030, 30, 11, "1:100")
    return c


def frame(c: Canvas) -> Canvas:
    return c.width(1.5).rect(20, 20, W - 40, H - 40).width(0.7)


def plan(c: Canvas, wall_x: float, areas: tuple[str, str], label: str) -> Canvas:
    # outer walls (double line)
    c.width(1.4).rect(100, 260, 600, 480).rect(115, 275, 570, 450).width(0.7)
    # internal wall position varies between revisions
    c.line(wall_x, 275, wall_x, 725).line(wall_x + 12, 275, wall_x + 12, 725)
    c.line(115, 500, wall_x, 500)
    # doors
    c.arc(wall_x, 340, 40, 1).line(wall_x, 340, wall_x - 40, 340)
    c.arc(300, 275, 45, 0).line(300, 275, 345, 275)
    # dimension line
    c.width(0.4).line(100, 230, 700, 230).line(100, 222, 100, 238).line(700, 222, 700, 238).text(380, 236, 10, "12.00")
    c.text(160, 620, 12, f"LIVING  {areas[0]} m2").text(160, 400, 12, "KITCHEN  14.20 m2")
    c.text(wall_x + 40, 600, 12, f"BEDROOM  {areas[1]} m2")
    c.text(100, 760, 14, label)
    return c


def elevation(c: Canvas) -> Canvas:
    c.width(1.4).line(60, 260, 760, 260).width(0.8).rect(120, 260, 560, 330)
    c.line(110, 590, 400, 760).line(400, 760, 690, 590)
    for x in (170, 330, 490):
        c.rect(x, 380, 90, 120).line(x + 45, 380, x + 45, 500)
    c.rect(600, 260, 50, 150)
    c.text(100, 790, 14, "SOUTH ELEVATION")
    return c


def detail(c: Canvas) -> Canvas:
    c.width(1.2).rect(200, 300, 300, 60).rect(200, 360, 40, 300)
    for i in range(12):
        c.width(0.3).line(205 + i * 24, 305, 225 + i * 24, 355)
    c.text(520, 330, 11, "Concrete slab 20 cm").text(260, 600, 11, "Insulated wall 30 cm")
    c.text(100, 790, 14, "DETAIL 1 - WALL TO SLAB JUNCTION")
    return c


def roof(c: Canvas) -> Canvas:
    c.width(1.2).rect(100, 260, 600, 480).line(100, 260, 400, 500).line(700, 260, 400, 500)
    c.line(100, 740, 400, 500).line(700, 740, 400, 500)
    c.width(0.5).line(250, 560, 250, 640).line(250, 640, 242, 626).line(250, 640, 258, 626).text(260, 600, 10, "30%")
    c.text(100, 790, 14, "ROOF PLAN")
    return c


def _page(sheet_id, title, rev, date, draw, tb_as_form=False) -> Page:
    c = frame(Canvas())
    draw(c)
    if tb_as_form:
        c.form("TB")
        return Page(W, H, c, {"TB": title_block(Canvas(), sheet_id, title, rev, date)})
    title_block(c, sheet_id, title, rev, date)
    return Page(W, H, c)


def old_set() -> bytes:
    pages = [
        _page("A-101", "Ground floor plan", "A", "2026-10-05", lambda c: plan(c, 430, ("32.50", "18.10"), "GROUND FLOOR")),
        _page("A-102", "First floor plan", "A", "2026-10-05", lambda c: plan(c, 470, ("35.30", "15.30"), "FIRST FLOOR")),
        _page("A-201", "Elevations", "A", "2026-10-05", elevation),
        _page("A-301", "Construction details", "A", "2026-10-05", detail),
    ]
    return write_pdf(pages, compress=False, title="Demo set - revision A (fictitious)")


def new_set() -> bytes:
    pages = [
        _page("A-210", "Elevations", "A", "2026-10-05", elevation, True),
        _page("A-101", "Ground floor plan", "B", "2026-11-20", lambda c: plan(c, 430, ("32.50", "18.10"), "GROUND FLOOR"), True),
        _page("A-401", "Roof plan", "A", "2026-11-20", roof, True),
        _page("A-102", "First floor plan", "B", "2026-11-20", lambda c: plan(c, 520, ("38.20", "12.40"), "FIRST FLOOR"), True),
    ]
    return write_pdf(pages, compress=True, title="Demo set - revision B (fictitious)")


MAP_CSV = "old,new\nA-201,A-210\n"


def write_inputs(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "old.pdf").write_bytes(old_set())
    (out / "new.pdf").write_bytes(new_set())
    (out / "map.csv").write_text(MAP_CSV, encoding="utf-8", newline="\n")


def run_demo(out: Path) -> int:
    from .cli import run_compare
    from .extract import ExtractError

    if out.exists() and any(out.iterdir()):
        raise ExtractError(f"{out}: folder is not empty; choose a new or empty folder")
    write_inputs(out)
    previous = os.environ.get("SOURCE_DATE_EPOCH")
    os.environ["SOURCE_DATE_EPOCH"] = DEMO_EPOCH
    codes = {}
    try:
        for name, map_path in (("auto", None), ("mapped", out / "map.csv")):
            buf = io.StringIO()
            codes[name] = run_compare(out / "old.pdf", out / "new.pdf", html_out=out / f"report-{name}.html",
                                      json_out=out / f"report-{name}.json", map_path=map_path, base=out, stream=buf)
            text = buf.getvalue().replace(str(out / f"report-{name}"), f"report-{name}")
            (out / f"summary-{name}.txt").write_text(text, encoding="utf-8", newline="\n")
            print(f"--- {name} pairing (exit code {codes[name]}) ---")
            print(text, end="")
    finally:
        if previous is None:
            os.environ.pop("SOURCE_DATE_EPOCH", None)
        else:
            os.environ["SOURCE_DATE_EPOCH"] = previous
    ok = codes == {"auto": 1, "mapped": 1}
    print(f"Demo {'OK' if ok else 'UNEXPECTED'}: differences found in both runs as expected" if ok else "Demo UNEXPECTED")
    return 0 if ok else 1
