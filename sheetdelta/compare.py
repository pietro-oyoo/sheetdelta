"""Pair sheets between two revisions and classify what changed."""

from __future__ import annotations

import csv
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .extract import ImagePlacement, PageContent, Segment, TextRun

DEFAULT_ID_PATTERN = r"\b[A-Z]{1,4}[-_.]?\d{1,4}(?:\.\d{1,3})?[A-Z]?\b"
DEFAULT_TITLEBLOCK = (0.62, 0.0, 1.0, 0.26)  # x0, y0, x1, y1 as fractions, origin bottom-left
DEFAULT_TOLERANCE = 0.5  # points

UNCHANGED = "unchanged"
TITLEBLOCK_ONLY = "titleblock_only"
DRAWING_CHANGED = "drawing_changed"
ADDED = "added"
REMOVED = "removed"
INCOMPLETE = "incomplete"
STATUS_ORDER = [INCOMPLETE, DRAWING_CHANGED, TITLEBLOCK_ONLY, ADDED, REMOVED, UNCHANGED]


class MapError(ValueError):
    """Raised for an invalid explicit sheet map."""


@dataclass
class Sheet:
    page: PageContent
    sheet_id: str | None
    id_where: str  # "title block", "page" or "none"

    @property
    def label(self) -> str:
        return self.sheet_id or f"page {self.page.number}"


@dataclass
class Change:
    kind: str  # "line", "text", "image"
    side: str  # "removed" (only in old) or "added" (only in new)
    zone: str  # "drawing" or "titleblock"
    element: Segment | TextRun | ImagePlacement


@dataclass
class SheetDiff:
    old: Sheet | None
    new: Sheet | None
    status: str
    how: str  # how the pair was made: "sheet ID", "map", or "-" for added/removed
    changes: list[Change] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        if self.old and self.new and self.old.label != self.new.label:
            return f"{self.old.label} -> {self.new.label}"
        return (self.new or self.old).label

    def count(self, zone: str) -> int:
        return sum(1 for c in self.changes if c.zone == zone)


@dataclass
class Comparison:
    diffs: list[SheetDiff]
    warnings: list[str]
    titleblock: tuple[float, float, float, float]
    tolerance: float
    id_pattern: str

    @property
    def counts(self) -> dict[str, int]:
        c = {s: 0 for s in STATUS_ORDER}
        for d in self.diffs:
            c[d.status] += 1
        return c

    @property
    def identical(self) -> bool:
        """True only when every sheet was fully read and nothing differs."""
        return all(d.status == UNCHANGED for d in self.diffs)


# ---------------------------------------------------------------- regions / ids

def parse_region(text: str) -> tuple[float, float, float, float]:
    try:
        values = tuple(float(v) for v in text.split(","))
    except ValueError as exc:
        raise ValueError(f"title block '{text}': expected four numbers x0,y0,x1,y1") from exc
    if len(values) != 4:
        raise ValueError(f"title block '{text}': expected four numbers x0,y0,x1,y1")
    x0, y0, x1, y1 = values
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        raise ValueError(f"title block '{text}': fractions must satisfy 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1")
    return values  # type: ignore[return-value]


def in_region(page: PageContent, point: tuple[float, float], region) -> bool:
    x0, y0, x1, y1 = region
    fx = point[0] / page.width if page.width else 0
    fy = point[1] / page.height if page.height else 0
    return x0 <= fx <= x1 and y0 <= fy <= y1


def normalize_id(value: str) -> str:
    return re.sub(r"\s+", "", value).upper()


def _baseline_lines(texts: list[TextRun]) -> list[TextRun]:
    """Join runs that share a baseline and size, left to right, so "A-" + "101" can still be read as "A-101"."""
    lines: list[TextRun] = []
    groups: dict[tuple, list[TextRun]] = defaultdict(list)
    for t in texts:
        groups[(round(t.y), round(t.size))].append(t)
    for runs in groups.values():
        if len(runs) < 2:
            continue
        runs.sort(key=lambda t: t.x)
        joined = runs[0].text
        end = runs[0].x + len(runs[0].text) * runs[0].size * 0.6
        for t in runs[1:]:
            gap = t.x - end
            joined += ("" if gap < 0.3 * t.size else " ") + t.text
            end = t.x + len(t.text) * t.size * 0.6
        lines.append(TextRun(runs[0].x, runs[0].y, max(r.size for r in runs), joined))
    return lines


def detect_id(page: PageContent, region, pattern: re.Pattern) -> tuple[str | None, str]:
    """Pick the sheet ID: a pattern match in the title block, preferring the largest text.

    Falls back to the whole page only when the title block has no match.
    """
    for where, texts in (
        ("title block", [t for t in page.texts if in_region(page, t.anchor, region)]),
        ("page", page.texts),
    ):
        candidates = []
        for t in texts + _baseline_lines(texts):
            for m in pattern.finditer(t.text):
                candidates.append((t.size, -t.y, t.x, m.group(0)))
        if candidates:
            candidates.sort(key=lambda c: (-c[0], c[1], c[2]))
            return normalize_id(candidates[0][3]), where
    return None, "none"


def build_sheets(pages: list[PageContent], region, pattern: re.Pattern) -> list[Sheet]:
    sheets = []
    for page in pages:
        sheet_id, where = detect_id(page, region, pattern)
        sheets.append(Sheet(page=page, sheet_id=sheet_id, id_where=where))
    return sheets


# ---------------------------------------------------------------- explicit map

def load_map(path: str | Path) -> list[tuple[str, str]]:
    """CSV with a header row `old,new`. Values are sheet IDs or `#<page>`; one side may be empty."""
    try:
        with open(path, newline="", encoding="utf-8-sig") as fh:
            rows = list(csv.reader(fh))
    except OSError as exc:
        raise MapError(f"{path}: cannot read map ({exc.strerror})") from exc
    except UnicodeDecodeError as exc:
        raise MapError(f"{path}: map is not UTF-8 text") from exc
    except csv.Error as exc:
        raise MapError(f"{path}: invalid CSV ({exc})") from exc
    if not rows or [c.strip().lower() for c in rows[0][:2]] != ["old", "new"]:
        raise MapError(f"{path}: first row must be the header 'old,new'")
    pairs = []
    for number, row in enumerate(rows[1:], start=2):
        if not row or all(not c.strip() for c in row) or row[0].lstrip().startswith("#!"):
            continue
        if len(row) < 2:
            raise MapError(f"{path}: line {number}: expected two columns")
        old, new = row[0].strip(), row[1].strip()
        if not old and not new:
            continue
        pairs.append((old, new))
    return pairs


def _resolve_ref(ref: str, sheets: list[Sheet], side: str) -> Sheet:
    if ref.startswith("#"):
        try:
            number = int(ref[1:])
        except ValueError as exc:
            raise MapError(f"map: '{ref}' is not a page reference like #3") from exc
        if not 1 <= number <= len(sheets):
            raise MapError(f"map: {side} set has no page {number}")
        return sheets[number - 1]
    matches = [s for s in sheets if s.sheet_id == normalize_id(ref)]
    if not matches:
        raise MapError(f"map: no sheet with ID '{ref}' in the {side} set")
    if len(matches) > 1:
        raise MapError(f"map: ID '{ref}' appears on several {side} pages; use #<page> instead")
    return matches[0]


# ---------------------------------------------------------------- pairing

def pair_sheets(old: list[Sheet], new: list[Sheet], mapping: list[tuple[str, str]] | None = None):
    """Return (pairs, removed, added, warnings). Pairs are (old, new, how)."""
    warnings: list[str] = []
    pairs: list[tuple[Sheet, Sheet, str]] = []
    used_old: set[int] = set()
    used_new: set[int] = set()
    forced_removed: list[Sheet] = []
    forced_added: list[Sheet] = []

    for old_ref, new_ref in mapping or []:
        o = _resolve_ref(old_ref, old, "old") if old_ref else None
        n = _resolve_ref(new_ref, new, "new") if new_ref else None
        if (o and id(o) in used_old) or (n and id(n) in used_new):
            raise MapError(f"map: a sheet is used twice ({old_ref or '-'} , {new_ref or '-'})")
        if o:
            used_old.add(id(o))
        if n:
            used_new.add(id(n))
        if o and n:
            pairs.append((o, n, "map"))
        elif o:
            forced_removed.append(o)
        else:
            forced_added.append(n)

    def unique(sheets: list[Sheet], used: set[int], side: str) -> dict[str, Sheet]:
        counts = Counter(s.sheet_id for s in sheets if s.sheet_id and id(s) not in used)
        for sheet_id, n in sorted(counts.items()):
            if n > 1:
                warnings.append(f"ID {sheet_id} appears on {n} pages of the {side} set: not paired automatically, use --map")
        for s in sheets:
            if not s.sheet_id and id(s) not in used:
                warnings.append(f"{side} page {s.page.number}: no sheet ID found: not paired automatically, use --map")
        return {s.sheet_id: s for s in sheets if s.sheet_id and id(s) not in used and counts[s.sheet_id] == 1}

    old_ids = unique(old, used_old, "old")
    new_ids = unique(new, used_new, "new")
    for sheet_id, o in old_ids.items():
        n = new_ids.get(sheet_id)
        if n:
            pairs.append((o, n, "sheet ID"))
            used_old.add(id(o))
            used_new.add(id(n))
    removed = forced_removed + [s for s in old if id(s) not in used_old]
    added = forced_added + [s for s in new if id(s) not in used_new]
    return pairs, removed, added, warnings


# ---------------------------------------------------------------- element diff

def _key(element, ndigits: int = 2):
    if isinstance(element, Segment):
        a = (round(element.x1, ndigits), round(element.y1, ndigits))
        b = (round(element.x2, ndigits), round(element.y2, ndigits))
        return ("line",) + (a + b if a <= b else b + a)
    if isinstance(element, TextRun):
        return ("text", round(element.x, ndigits), round(element.y, ndigits), element.text)
    return ("image", round(element.x0, ndigits), round(element.y0, ndigits),
            round(element.x1, ndigits), round(element.y1, ndigits), element.digest)


def _coords(element) -> tuple[float, ...]:
    if isinstance(element, Segment):
        a, b = (element.x1, element.y1), (element.x2, element.y2)
        return a + b if a <= b else b + a
    if isinstance(element, TextRun):
        return (element.x, element.y)
    return (element.x0, element.y0, element.x1, element.y1)


def _label(element) -> tuple:
    if isinstance(element, TextRun):
        return ("text", element.text)
    if isinstance(element, ImagePlacement):
        return ("image", element.digest)
    return ("line",)


def _close(a, b, tol: float) -> bool:
    ca, cb = _coords(a), _coords(b)
    if isinstance(a, Segment):  # either direction
        a1, a2 = (a.x1, a.y1, a.x2, a.y2), (a.x2, a.y2, a.x1, a.y1)
        return any(all(abs(p - q) <= tol for p, q in zip(alt, (b.x1, b.y1, b.x2, b.y2))) for alt in (a1, a2))
    return all(abs(p - q) <= tol for p, q in zip(ca, cb))


def diff_elements(old: list, new: list, tol: float) -> tuple[list, list]:
    """Return (only_in_old, only_in_new) using exact keys, then a tolerance pass."""
    new_by_key: dict[tuple, list] = defaultdict(list)
    for e in new:
        new_by_key[_key(e)].append(e)
    leftover_old = []
    for e in old:
        bucket = new_by_key.get(_key(e))
        if bucket:
            bucket.pop()
        else:
            leftover_old.append(e)
    leftover_new = [e for bucket in new_by_key.values() for e in bucket]
    if not leftover_old or not leftover_new or tol <= 0:
        return leftover_old, leftover_new

    # note: matching is greedy; elements closer to each other than the tolerance may be paired sub-optimally
    cell = max(tol, 1e-6) * 2
    grid: dict[tuple, list] = defaultdict(list)
    for e in leftover_new:
        x, y = e.anchor
        grid[(_label(e), int(x // cell), int(y // cell))].append(e)
    matched_new: set[int] = set()
    still_old = []
    for e in leftover_old:
        x, y = e.anchor
        gx, gy = int(x // cell), int(y // cell)
        found = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for cand in grid.get((_label(e), gx + dx, gy + dy), []):
                    if id(cand) not in matched_new and _close(e, cand, tol):
                        found = cand
                        break
                if found:
                    break
            if found:
                break
        if found:
            matched_new.add(id(found))
        else:
            still_old.append(e)
    still_new = [e for e in leftover_new if id(e) not in matched_new]
    return still_old, still_new


def _kind(element) -> str:
    return "line" if isinstance(element, Segment) else "text" if isinstance(element, TextRun) else "image"


def diff_pages(old: PageContent, new: PageContent, region, tol: float) -> tuple[list[Change], list[str], bool]:
    """Return (changes, notes, page_size_changed)."""
    notes = []
    changes: list[Change] = []
    size_changed = abs(old.width - new.width) > tol or abs(old.height - new.height) > tol
    if size_changed:
        notes.append(f"page size changed from {old.width:.0f}x{old.height:.0f} pt to {new.width:.0f}x{new.height:.0f} pt")
    for attr in ("segments", "texts", "images"):
        gone, came = diff_elements(getattr(old, attr), getattr(new, attr), tol)
        for e in gone:
            zone = "titleblock" if in_region(old, e.anchor, region) else "drawing"
            changes.append(Change(_kind(e), "removed", zone, e))
        for e in came:
            zone = "titleblock" if in_region(new, e.anchor, region) else "drawing"
            changes.append(Change(_kind(e), "added", zone, e))
    return changes, notes, size_changed


def _natural(text: str):
    return [(0, int(t), "") if t.isascii() and t.isdigit() else (1, 0, t) for t in re.split(r"(\d+)", text) if t]


def compare(old_pages: list[PageContent], new_pages: list[PageContent], *, region=DEFAULT_TITLEBLOCK,
            id_pattern: str = DEFAULT_ID_PATTERN, tolerance: float = DEFAULT_TOLERANCE,
            mapping: list[tuple[str, str]] | None = None) -> Comparison:
    pattern = re.compile(id_pattern)
    old = build_sheets(old_pages, region, pattern)
    new = build_sheets(new_pages, region, pattern)
    pairs, removed, added, warnings = pair_sheets(old, new, mapping)
    diffs: list[SheetDiff] = []
    for o, n, how in pairs:
        changes, notes, size_changed = diff_pages(o.page, n.page, region, tolerance)
        notes = o.page.notes + n.page.notes + notes
        if o.page.incomplete or n.page.incomplete:
            status = INCOMPLETE  # never claim "unchanged" or "title block only" for a page not fully read
        elif any(c.zone == "drawing" for c in changes) or size_changed:
            status = DRAWING_CHANGED
        elif changes:
            status = TITLEBLOCK_ONLY
        else:
            status = UNCHANGED
        diffs.append(SheetDiff(o, n, status, how, changes, notes))
    for s in removed:
        diffs.append(SheetDiff(s, None, REMOVED, "-", notes=list(s.page.notes)))
    for s in added:
        diffs.append(SheetDiff(None, s, ADDED, "-", notes=list(s.page.notes)))
    diffs.sort(key=lambda d: (_natural(d.label), d.old.page.number if d.old else 0, d.new.page.number if d.new else 0))
    return Comparison(diffs, warnings, tuple(region), tolerance, id_pattern)
