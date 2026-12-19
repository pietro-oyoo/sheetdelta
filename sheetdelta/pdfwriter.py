"""Tiny deterministic PDF writer used for the synthetic demo and the tests.

It supports what the demo drawings need: lines, rectangles, Bezier arcs,
Helvetica text, optional Flate compression and form XObjects. It is not a
general-purpose PDF library.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass, field


def _fmt(v: float) -> str:
    text = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


@dataclass
class Canvas:
    """Accumulates content-stream operators."""

    ops: list[str] = field(default_factory=list)

    def raw(self, op: str) -> "Canvas":
        self.ops.append(op)
        return self

    def width(self, w: float) -> "Canvas":
        return self.raw(f"{_fmt(w)} w")

    def gray(self, g: float) -> "Canvas":
        return self.raw(f"{_fmt(g)} G")

    def line(self, x1, y1, x2, y2) -> "Canvas":
        return self.raw(f"{_fmt(x1)} {_fmt(y1)} m {_fmt(x2)} {_fmt(y2)} l S")

    def rect(self, x, y, w, h) -> "Canvas":
        return self.raw(f"{_fmt(x)} {_fmt(y)} {_fmt(w)} {_fmt(h)} re S")

    def arc(self, cx, cy, r, quadrant: int = 0) -> "Canvas":
        """Quarter circle (door swing). quadrant 0..3 counter-clockwise from +x."""
        k = 0.5523 * r
        pts = [
            ((cx + r, cy), (cx + r, cy + k), (cx + k, cy + r), (cx, cy + r)),
            ((cx, cy + r), (cx - k, cy + r), (cx - r, cy + k), (cx - r, cy)),
            ((cx - r, cy), (cx - r, cy - k), (cx - k, cy - r), (cx, cy - r)),
            ((cx, cy - r), (cx + k, cy - r), (cx + r, cy - k), (cx + r, cy)),
        ][quadrant % 4]
        (x0, y0), (x1, y1), (x2, y2), (x3, y3) = pts
        return self.raw(
            f"{_fmt(x0)} {_fmt(y0)} m {_fmt(x1)} {_fmt(y1)} {_fmt(x2)} {_fmt(y2)} {_fmt(x3)} {_fmt(y3)} c S"
        )

    def text(self, x, y, size, text: str) -> "Canvas":
        return self.raw(f"BT /F1 {_fmt(size)} Tf {_fmt(x)} {_fmt(y)} Td ({_escape(text)}) Tj ET")

    def form(self, name: str) -> "Canvas":
        return self.raw(f"q /{name} Do Q")

    def data(self) -> bytes:
        return ("\n".join(self.ops) + "\n").encode("latin-1")


@dataclass
class Page:
    width: float
    height: float
    canvas: Canvas
    forms: dict[str, Canvas] = field(default_factory=dict)
    origin: tuple[float, float] = (0.0, 0.0)  # lower-left corner of the MediaBox
    rotate: int = 0
    # test hooks for malformed input (never used by the demo): raw text spliced into the objects
    mediabox_raw: str | None = None
    dict_extra: str = ""
    resources_extra: str = ""
    form_resources_extra: str = ""  # "{self}" is replaced by the form's own reference


def write_pdf(pages: list[Page], compress: bool = False, title: str = "") -> bytes:
    """Serialise pages to PDF bytes. Output is deterministic (no dates or IDs)."""
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    def stream(data: bytes, extra: str = "") -> bytes:
        if compress:
            data = zlib.compress(data, 9)
            extra += " /Filter /FlateDecode"
        return f"<< /Length {len(data)}{extra} >>\nstream\n".encode() + data + b"\nendstream"

    catalog = add(b"")  # placeholder, filled below
    pages_id = add(b"")
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    kids = []
    for page in pages:
        form_refs = {}
        for name, canvas in sorted(page.forms.items()):
            bbox = f"[0 0 {_fmt(page.width)} {_fmt(page.height)}]"
            own = f"{len(objects) + 1} 0 R"
            extra = page.form_resources_extra.replace("{self}", own)
            form_refs[name] = add(
                stream(canvas.data(), f" /Type /XObject /Subtype /Form /BBox {bbox} /Resources << /Font << /F1 {font} 0 R >>{extra} >>")
            )
        content = add(stream(page.canvas.data()))
        xobj = ""
        if form_refs:
            xobj = " /XObject << " + " ".join(f"/{n} {r} 0 R" for n, r in form_refs.items()) + " >>"
        kids.append(
            add(
                (
                    f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox "
                    + (page.mediabox_raw or f"[{_fmt(page.origin[0])} {_fmt(page.origin[1])} "
                       f"{_fmt(page.origin[0] + page.width)} {_fmt(page.origin[1] + page.height)}]")
                    + f"{f' /Rotate {page.rotate}' if page.rotate else ''}{page.dict_extra} "
                    f"/Resources << /Font << /F1 {font} 0 R >>{xobj}{page.resources_extra} >> /Contents {content} 0 R >>"
                ).encode()
            )
        )
    objects[catalog - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode()
    objects[pages_id - 1] = (
        f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>".encode()
    )
    info = add(f"<< /Title ({_escape(title)}) /Producer (sheetdelta demo writer) >>".encode()) if title else None

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    trailer = f"<< /Size {len(objects) + 1} /Root {catalog} 0 R"
    if info:
        trailer += f" /Info {info} 0 R"
    out += f"trailer\n{trailer} >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)
