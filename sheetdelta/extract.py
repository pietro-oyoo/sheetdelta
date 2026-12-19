"""Extract comparable primitives from PDF pages.

Each page becomes a list of line segments (paths flattened, in page space),
text runs with their origin, and image placements with a digest of the image
data. Only what is painted is kept: clipping paths and paths ended with `n`
are discarded. Coordinates are PDF points with the origin at the lower-left
corner of the MediaBox.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PdfReadError, PyPdfError
from pypdf.generic import ContentStream

from .fonts import FontDecoder, raw_bytes

Matrix = tuple[float, float, float, float, float, float]
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
PAINT_OPS = {b"S", b"s", b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*"}
CURVE_STEPS = 8
MAX_FORM_DEPTH = 12
MAX_OPERATIONS = 2_000_000  # per page, forms included: stops self-replicating form XObjects


class ExtractError(ValueError):
    """Raised when a PDF cannot be read."""


@dataclass(frozen=True)
class Segment:
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def anchor(self) -> tuple[float, float]:
        return ((self.x1 + self.x2) / 2, (self.y1 + self.y2) / 2)


@dataclass(frozen=True)
class TextRun:
    x: float
    y: float
    size: float
    text: str

    @property
    def anchor(self) -> tuple[float, float]:
        return (self.x, self.y)


@dataclass(frozen=True)
class ImagePlacement:
    x0: float
    y0: float
    x1: float
    y1: float
    digest: str

    @property
    def anchor(self) -> tuple[float, float]:
        return ((self.x0 + self.x1) / 2, (self.y0 + self.y1) / 2)


@dataclass
class PageContent:
    number: int  # 1-based
    width: float
    height: float
    rotation: int
    segments: list[Segment] = field(default_factory=list)
    texts: list[TextRun] = field(default_factory=list)
    images: list[ImagePlacement] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    incomplete: bool = False  # part of the page could not be read: its comparison is not reliable

    def fail(self, note: str) -> None:
        self.incomplete = True
        if note not in self.notes:
            self.notes.append(note)


def _mapping(obj) -> dict:
    """Resolve a PDF dictionary; anything else (malformed file) becomes an empty dict."""
    obj = _resolve(obj)
    return obj if hasattr(obj, "get") and hasattr(obj, "__contains__") else {}


def multiply(m: Matrix, n: Matrix) -> Matrix:
    """Return m x n (apply m first, then n), as in the PDF `cm` operator."""
    a1, b1, c1, d1, e1, f1 = m
    a2, b2, c2, d2, e2, f2 = n
    return (
        a1 * a2 + b1 * c2,
        a1 * b2 + b1 * d2,
        c1 * a2 + d1 * c2,
        c1 * b2 + d1 * d2,
        e1 * a2 + f1 * c2 + e2,
        e1 * b2 + f1 * d2 + f2,
    )


def apply(m: Matrix, x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


def _num(values) -> list[float]:
    return [float(v) for v in values]


def _resolve(obj):
    return obj.get_object() if hasattr(obj, "get_object") else obj


def _bezier(p0, p1, p2, p3) -> list[tuple[float, float]]:
    pts = []
    for i in range(1, CURVE_STEPS + 1):
        t = i / CURVE_STEPS
        u = 1 - t
        pts.append(
            (
                u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1],
            )
        )
    return pts


class _GraphicsWalker:
    def __init__(self, reader: PdfReader, page: PageContent, origin: tuple[float, float]):
        self.reader = reader
        self.page = page
        self.ox, self.oy = origin
        self._image_digests: dict[int, str] = {}
        self._decoders: dict[int, FontDecoder] = {}
        self._budget = MAX_OPERATIONS
        self._forms: list[int] = []  # forms being walked, to stop a form that draws itself

    def _pt(self, ctm: Matrix, x: float, y: float) -> tuple[float, float]:
        px, py = apply(ctm, x, y)
        if not (math.isfinite(px) and math.isfinite(py)):
            raise ValueError("non-finite coordinate")
        return (px - self.ox, py - self.oy)

    def _image(self, ctm: Matrix, digest: str) -> None:
        corners = [self._pt(ctm, x, y) for x, y in ((0, 0), (1, 0), (0, 1), (1, 1))]
        xs = [c[0] for c in corners]
        ys = [c[1] for c in corners]
        self.page.images.append(ImagePlacement(min(xs), min(ys), max(xs), max(ys), digest))

    def _digest(self, xobj) -> str:
        key = id(xobj)
        if key not in self._image_digests:
            try:
                data = xobj.get_data()
            except Exception:  # undecodable filters: fall back to the raw bytes
                data = getattr(xobj, "_data", b"") or b""
            self._image_digests[key] = hashlib.sha256(data).hexdigest()[:16]
        return self._image_digests[key]

    def walk(self, stream, resources, ctm: Matrix, depth: int = 0, text_state=None) -> None:
        if stream is None:
            return
        if depth > MAX_FORM_DEPTH:
            self.page.fail("form XObjects nested too deeply; inner content skipped")
            return
        try:
            content = stream if isinstance(stream, ContentStream) else ContentStream(stream, self.reader)
            operations = content.operations
        except Exception as exc:  # one bad token makes pypdf drop the whole stream
            self.page.fail(f"content stream could not be parsed ({type(exc).__name__}: {str(exc)[:120]})")
            return
        resources = _mapping(resources)
        # text state belongs to the graphics state: saved by q, restored by Q, inherited by forms
        decoder, font_size, leading = text_state or (FontDecoder(None), 0.0, 0.0)
        stack: list[tuple] = []
        tm = tlm = IDENTITY
        run = None
        path: list[tuple[tuple[float, float], tuple[float, float]]] = []
        cur = start = None  # in user space of the current ctm, already transformed
        for operands, op in operations:
            self._budget -= 1
            if self._budget < 0:
                self.page.fail(f"more than {MAX_OPERATIONS:,} drawing operations on one page; the rest was skipped")
                return
            try:
                if op == b"q":
                    stack.append((ctm, decoder, font_size, leading))
                elif op == b"Q":
                    if stack:
                        ctm, decoder, font_size, leading = stack.pop()
                elif op == b"cm":
                    ctm = multiply(tuple(_num(operands)), ctm)
                elif op == b"m":
                    cur = start = self._pt(ctm, *_num(operands))
                elif op == b"l":
                    p = self._pt(ctm, *_num(operands))
                    if cur is not None:
                        path.append((cur, p))
                    cur = p
                elif op in (b"c", b"v", b"y"):
                    vals = _num(operands)
                    if cur is None:
                        continue
                    inv = _invert(ctm)
                    p0 = apply(inv, cur[0] + self.ox, cur[1] + self.oy)
                    if op == b"c":
                        p1, p2, p3 = (vals[0], vals[1]), (vals[2], vals[3]), (vals[4], vals[5])
                    elif op == b"v":
                        p1, p2, p3 = p0, (vals[0], vals[1]), (vals[2], vals[3])
                    else:
                        p1, p2, p3 = (vals[0], vals[1]), (vals[2], vals[3]), (vals[2], vals[3])
                    prev = cur
                    for q in _bezier(p0, p1, p2, p3):
                        nxt = self._pt(ctm, *q)
                        path.append((prev, nxt))
                        prev = nxt
                    cur = prev
                elif op == b"h":
                    if cur is not None and start is not None and cur != start:
                        path.append((cur, start))
                    cur = start
                elif op == b"re":
                    x, y, w, h = _num(operands)
                    pts = [self._pt(ctm, x, y), self._pt(ctm, x + w, y), self._pt(ctm, x + w, y + h), self._pt(ctm, x, y + h)]
                    for i in range(4):
                        path.append((pts[i], pts[(i + 1) % 4]))
                    cur = start = pts[0]
                elif op in PAINT_OPS:
                    for a, b in path:
                        if a != b:
                            self.page.segments.append(Segment(a[0], a[1], b[0], b[1]))
                    path = []
                    cur = start = None
                elif op == b"n":
                    path = []
                    cur = start = None
                elif op == b"BT":
                    tm = tlm = IDENTITY
                    run = None
                elif op == b"ET":
                    self._flush(run)
                    run = None
                elif op == b"Tf":
                    decoder = self._decoder(resources, operands[0])
                    font_size = float(operands[1])
                elif op == b"TL":
                    leading = float(operands[0])
                elif op in (b"Td", b"TD"):
                    tx, ty = _num(operands)
                    if op == b"TD":
                        leading = -ty
                    tlm = tm = multiply((1, 0, 0, 1, tx, ty), tlm)
                    self._flush(run)
                    run = None
                elif op == b"Tm":
                    tlm = tm = tuple(_num(operands))
                    self._flush(run)
                    run = None
                elif op == b"T*":
                    tlm = tm = multiply((1, 0, 0, 1, 0, -leading), tlm)
                    self._flush(run)
                    run = None
                elif op in (b"Tj", b"TJ", b"'", b'"'):
                    if op in (b"'", b'"'):
                        tlm = tm = multiply((1, 0, 0, 1, 0, -leading), tlm)
                        self._flush(run)
                        run = None
                    text = self._show_text(operands, op, decoder)
                    if run is None:
                        m = multiply(tm, ctm)
                        x, y = apply(m, 0, 0)
                        run = [x - self.ox, y - self.oy, font_size * math.hypot(m[2], m[3]), text]
                    else:
                        run[3] += text
                elif op == b"Do":
                    self._do(operands[0], resources, ctm, depth, (decoder, font_size, leading))
                elif op == b"INLINE IMAGE":
                    data = operands.get("data", b"") if isinstance(operands, dict) else b""
                    self._image(ctm, hashlib.sha256(bytes(data)).hexdigest()[:16])
            except Exception as exc:
                name = op.decode("latin-1", "replace") if isinstance(op, bytes) else str(op)
                self.page.fail(f"malformed '{name[:20]}' operator skipped ({type(exc).__name__})")

    def _flush(self, run) -> None:
        if run is None:
            return
        text = " ".join(run[3].split())
        if text:
            self.page.texts.append(TextRun(round(run[0], 3), round(run[1], 3), round(run[2], 2), text))

    def _decoder(self, resources, name) -> FontDecoder:
        fonts = _mapping(resources.get("/Font"))
        font = _mapping(fonts.get(name)) if name in fonts else None
        if not font:
            self.page.notes.append(f"font {name} not found; text decoded as Windows-1252")
            return FontDecoder(None)
        key = id(font)
        if key not in self._decoders:
            self._decoders[key] = FontDecoder(font)
        return self._decoders[key]

    @staticmethod
    def _show_text(operands, op, decoder: FontDecoder) -> str:
        if op == b"TJ":
            parts = []
            for element in operands[0]:
                if isinstance(element, (int, float)) or hasattr(element, "as_numeric"):
                    if float(element) < -200:  # a large kerning gap reads as a word space
                        parts.append(" ")
                else:
                    parts.append(decoder.decode(raw_bytes(element)))
            return "".join(parts)
        return decoder.decode(raw_bytes(operands[-1]))

    def _do(self, name, resources, ctm: Matrix, depth: int, text_state) -> None:
        xobjects = _mapping(resources.get("/XObject"))
        if name not in xobjects:
            self.page.fail(f"XObject {str(name)[:40]} not found")
            return
        ref = xobjects[name]
        xobj = _mapping(ref)
        subtype = xobj.get("/Subtype")
        if subtype == "/Image":
            self._image(ctm, self._digest(xobj))
        elif subtype == "/Form":
            key = getattr(ref, "idnum", None) or id(xobj)
            if key in self._forms:
                self.page.fail("a form XObject draws itself (cycle); repeated content skipped")
                return
            matrix = tuple(_num(xobj.get("/Matrix", IDENTITY)))
            self._forms.append(key)
            try:
                self.walk(xobj, xobj.get("/Resources", resources), multiply(matrix, ctm), depth + 1, text_state)
            finally:
                self._forms.pop()


def _invert(m: Matrix) -> Matrix:
    a, b, c, d, e, f = m
    det = a * d - b * c
    if abs(det) < 1e-12:
        raise ZeroDivisionError("singular matrix")
    ia, ib, ic, id_ = d / det, -b / det, -c / det, a / det
    return (ia, ib, ic, id_, -(e * ia + f * ic), -(e * ib + f * id_))


def load_pdf(path: str | Path) -> list[PageContent]:
    """Read every page of a PDF. Raises ExtractError for unreadable input."""
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            raise ExtractError(f"{path}: encrypted PDFs are not supported")
        pages = list(reader.pages)
    except ExtractError:
        raise
    except (PyPdfError, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ExtractError(f"{path}: cannot read PDF ({type(exc).__name__}: {exc})") from exc
    out: list[PageContent] = []
    for number, page in enumerate(pages, start=1):
        content = PageContent(number=number, width=0.0, height=0.0, rotation=0)
        try:
            # a MediaBox may list its corners in any order: normalise it
            x0, y0, x1, y1 = (float(v) for v in page.mediabox)
            origin = (min(x0, x1), min(y0, y1))
            content.width, content.height = abs(x1 - x0), abs(y1 - y0)
            try:
                content.rotation = int(page.get("/Rotate", 0) or 0) % 360
            except (TypeError, ValueError):
                content.notes.append("invalid /Rotate value ignored")
            if content.rotation:
                content.notes.append(f"page /Rotate {content.rotation} is ignored: coordinates are unrotated")
            walker = _GraphicsWalker(reader, content, origin)
            walker.walk(page.get_contents(), page.get("/Resources"), IDENTITY)
        except Exception as exc:  # whatever went wrong, the page is reported as incomplete, never as unchanged
            content.fail(f"page could not be fully read ({type(exc).__name__}: {str(exc)[:120]})")
        out.append(content)
    return out
