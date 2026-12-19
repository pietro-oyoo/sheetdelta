"""Text, JSON and self-contained HTML (inline SVG) reports."""

from __future__ import annotations

import hashlib
import html
import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .compare import (
    ADDED,
    DRAWING_CHANGED,
    INCOMPLETE,
    REMOVED,
    STATUS_ORDER,
    TITLEBLOCK_ONLY,
    UNCHANGED,
    Comparison,
    SheetDiff,
)
from .extract import ImagePlacement, PageContent, Segment, TextRun

LABELS = {
    INCOMPLETE: "Incomplete",
    DRAWING_CHANGED: "Drawing changed",
    TITLEBLOCK_ONLY: "Title block only",
    ADDED: "Added",
    REMOVED: "Removed",
    UNCHANGED: "Unchanged",
}
MEANING = {
    INCOMPLETE: "part of the page could not be read: the comparison is not reliable, check the sheet by eye",
    DRAWING_CHANGED: "lines, text or images changed outside the title block (title block may also have changed)",
    TITLEBLOCK_ONLY: "only the title block changed (revision letter, date, ...): the drawing itself is the same",
    ADDED: "sheet present only in the new set",
    REMOVED: "sheet present only in the old set",
    UNCHANGED: "no differences above the tolerance",
}
MAX_UNCHANGED_LINES = 40000


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def generated_at() -> str:
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    if epoch and epoch.isdigit():
        moment = datetime.fromtimestamp(int(epoch), tz=timezone.utc)
    else:
        moment = datetime.now(tz=timezone.utc).replace(microsecond=0)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def text_changes(diff: SheetDiff, radius: float = 40.0) -> list[dict]:
    """Pair removed/added text runs in the same zone and close together as 'old -> new'."""
    removed = [c for c in diff.changes if c.kind == "text" and c.side == "removed"]
    added = [c for c in diff.changes if c.kind == "text" and c.side == "added"]
    used: set[int] = set()
    out = []
    grid: dict[tuple, list] = {}
    for a in added:  # spatial buckets keep this linear on pages with many text changes
        x, y = a.element.anchor
        grid.setdefault((a.zone, int(x // radius), int(y // radius)), []).append(a)
    for r in sorted(removed, key=lambda c: (-c.element.y, c.element.x)):
        best, best_d = None, radius
        rx, ry = r.element.anchor
        gx, gy = int(rx // radius), int(ry // radius)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for a in grid.get((r.zone, gx + dx, gy + dy), ()):
                    if id(a) in used:
                        continue
                    d = math.dist(r.element.anchor, a.element.anchor)
                    if d <= best_d:
                        best, best_d = a, d
        if best:
            used.add(id(best))
            out.append({"zone": r.zone, "old": r.element.text, "new": best.element.text})
        else:
            out.append({"zone": r.zone, "old": r.element.text, "new": None})
    # second pass: a label that moved further keeps its first word ("BEDROOM 15.30" -> "BEDROOM 11.50")
    by_word: dict[tuple, list] = {}
    for a in added:
        if id(a) not in used and a.element.text.split():
            by_word.setdefault((a.zone, a.element.text.split()[0]), []).append(a)
    for entry in out:
        if entry["new"] is not None or not entry["old"].split():
            continue
        word = entry["old"].split()[0]
        candidates = [a for a in by_word.get((entry["zone"], word), []) if id(a) not in used]
        if len(candidates) == 1:
            used.add(id(candidates[0]))
            entry["new"] = candidates[0].element.text
    for a in sorted(added, key=lambda c: (-c.element.y, c.element.x)):
        if id(a) not in used:
            out.append({"zone": a.zone, "old": None, "new": a.element.text})
    return out


def to_dict(cmp: Comparison, old_path, new_path, map_path=None, base: Path | None = None) -> dict:
    def show(p):
        if p is None:
            return None
        if base is None:
            return str(p)
        try:
            return os.path.relpath(p, base).replace(os.sep, "/")
        except ValueError:
            return str(p)

    inputs = [{"role": "old", "path": show(old_path), "sha256": sha256_file(old_path)},
              {"role": "new", "path": show(new_path), "sha256": sha256_file(new_path)}]
    if map_path:
        inputs.append({"role": "map", "path": show(map_path), "sha256": sha256_file(map_path)})
    return {
        "tool": "sheetdelta",
        "version": __version__,
        "generated_at": generated_at(),
        "inputs": inputs,
        "settings": {"titleblock": list(cmp.titleblock), "tolerance_pt": cmp.tolerance, "id_pattern": cmp.id_pattern},
        "identical": cmp.identical,
        "counts": cmp.counts,
        "warnings": cmp.warnings,
        "sheets": [
            {
                "label": d.label,
                "status": d.status,
                "paired_by": d.how,
                "old_page": d.old.page.number if d.old else None,
                "new_page": d.new.page.number if d.new else None,
                "old_id": d.old.sheet_id if d.old else None,
                "new_id": d.new.sheet_id if d.new else None,
                "drawing_changes": d.count("drawing"),
                "titleblock_changes": d.count("titleblock"),
                "text_changes": text_changes(d),
                "notes": d.notes,
            }
            for d in cmp.diffs
        ],
    }


def to_text(data: dict) -> str:
    lines = [f"SheetDelta {data['version']}",
             "Counts: " + ", ".join(f"{LABELS[s]} {data['counts'][s]}" for s in STATUS_ORDER), ""]
    width = max([len(s["label"]) for s in data["sheets"]] + [5])
    for s in data["sheets"]:
        pages = f"old p{s['old_page'] or '-'} / new p{s['new_page'] or '-'}"
        detail = ""
        if s["status"] in (DRAWING_CHANGED, TITLEBLOCK_ONLY, INCOMPLETE):
            detail = f"  drawing {s['drawing_changes']}, title block {s['titleblock_changes']} element(s)"
        lines.append(f"  {s['label']:<{width}}  {LABELS[s['status']]:<16}  {pages}{detail}")
    for s in data["sheets"]:
        for note in s["notes"]:
            lines.append(f"  note ({s['label']}): {''.join(ch if ch.isprintable() else ' ' for ch in note)}")
    for w in data["warnings"]:
        lines.append(f"  warning: {w}")
    return "\n".join(lines) + "\n"


def to_json(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


# ---------------------------------------------------------------- SVG

def _f(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _bbox(elements) -> tuple[float, float, float, float] | None:
    xs, ys = [], []
    for e in elements:
        if isinstance(e, Segment):
            xs += [e.x1, e.x2]
            ys += [e.y1, e.y2]
        elif isinstance(e, TextRun):
            xs += [e.x, e.x + max(len(e.text), 1) * e.size * 0.5]
            ys += [e.y, e.y + e.size]
        else:
            xs += [e.x0, e.x1]
            ys += [e.y0, e.y1]
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def render_svg(page: PageContent, highlight: dict[int, str], region, cluster, label: str) -> str:
    """Draw a page; elements whose id() is in `highlight` get that CSS class."""
    w, h = page.width, page.height
    parts = [
        f'<svg viewBox="0 0 {_f(w)} {_f(h)}" role="img" aria-label="{html.escape(label)}" '
        f'xmlns="http://www.w3.org/2000/svg" preserveAspectRatio="xMidYMid meet">',
        f'<rect class="paper" x="0" y="0" width="{_f(w)}" height="{_f(h)}"/>',
    ]
    plain, marked = [], []
    for seg in page.segments:
        (marked if id(seg) in highlight else plain).append(seg)
    if len(plain) > MAX_UNCHANGED_LINES:
        plain = plain[:MAX_UNCHANGED_LINES]
    if plain:
        d = "".join(f"M{_f(s.x1)} {_f(h - s.y1)}L{_f(s.x2)} {_f(h - s.y2)}" for s in plain)
        parts.append(f'<path class="ln" d="{d}"/>')
    for img in page.images:
        cls = highlight.get(id(img), "im")
        parts.append(f'<rect class="{cls} img" x="{_f(img.x0)}" y="{_f(h - img.y1)}" '
                     f'width="{_f(img.x1 - img.x0)}" height="{_f(img.y1 - img.y0)}"/>')
    for t in page.texts:
        cls = highlight.get(id(t), "tx")
        size = max(t.size, 1.0)
        parts.append(f'<text class="{cls}" x="{_f(t.x)}" y="{_f(h - t.y)}" font-size="{_f(size)}">{html.escape(t.text)}</text>')
    for seg in marked:
        parts.append(f'<line class="{highlight[id(seg)]}" x1="{_f(seg.x1)}" y1="{_f(h - seg.y1)}" '
                     f'x2="{_f(seg.x2)}" y2="{_f(h - seg.y2)}"/>')
    x0, y0, x1, y1 = region
    parts.append(f'<rect class="tb" x="{_f(x0 * w)}" y="{_f(h - y1 * h)}" width="{_f((x1 - x0) * w)}" height="{_f((y1 - y0) * h)}"/>')
    if cluster:
        cx0, cy0, cx1, cy1 = cluster
        pad = 12
        parts.append(f'<rect class="cl" x="{_f(cx0 - pad)}" y="{_f(h - cy1 - pad)}" '
                     f'width="{_f(cx1 - cx0 + 2 * pad)}" height="{_f(cy1 - cy0 + 2 * pad)}"/>')
    parts.append("</svg>")
    return "".join(parts)


_CSS = """
:root{--ink:#1d2327;--muted:#5b6670;--line:#d9dee3;--bg:#fafbfc;
--chg:#9b1c1c;--chg-bg:#fbe3e3;--tb:#7a5a00;--tb-bg:#fdf3d7;--add:#1e6b3a;--add-bg:#e5f4ea;
--rem:#4b4f8a;--rem-bg:#e8e9f8;--same:#4d5760;--same-bg:#eceff1}
*{box-sizing:border-box}
body{margin:0;font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:var(--ink);background:var(--bg)}
main{max-width:1400px;margin:0 auto;padding:32px 24px 64px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:32px 0 12px}h3{font-size:16px;margin:0}
.sub{color:var(--muted);margin:0 0 20px}
.counts{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 16px;padding:0;list-style:none}
.counts li{padding:6px 12px;border-radius:6px;font-size:14px}
.counts li.zero{background:#f1f3f5;color:#5f6b76}
table{width:100%;border-collapse:collapse;background:#fff;border:1px solid var(--line)}
th,td{text-align:left;vertical-align:top;padding:8px 12px;border-bottom:1px solid var(--line);font-size:14px}
th{background:#f1f3f5;font-weight:600}td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
code{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:13px;word-break:break-all}
.badge{display:inline-block;padding:2px 8px;border-radius:999px;font-size:12px;font-weight:600;white-space:nowrap}
.s-drawing_changed{color:var(--chg);background:var(--chg-bg)}.s-titleblock_only{color:var(--tb);background:var(--tb-bg)}
.s-added{color:var(--add);background:var(--add-bg)}.s-removed{color:var(--rem);background:var(--rem-bg)}
.s-unchanged{color:var(--same);background:var(--same-bg)}.s-incomplete{color:#fff;background:#9b1c1c}
details.sheet{background:#fff;border:1px solid var(--line);border-radius:8px;margin:0 0 16px}
details.sheet>summary{cursor:pointer;padding:12px 16px;display:flex;gap:12px;align-items:center;flex-wrap:wrap}
details.sheet>summary .muted{font-size:13px}
.body{padding:0 16px 16px}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:16px}
@media (max-width:900px){.pair{grid-template-columns:1fr}}
figure{margin:0;border:1px solid var(--line);border-radius:6px;overflow:hidden;background:#fff}
figcaption{padding:6px 10px;font-size:13px;color:var(--muted);border-bottom:1px solid var(--line);background:#f8f9fa}
figure svg{display:block;width:100%;height:auto}
.empty{display:flex;align-items:center;justify-content:center;min-height:200px;color:var(--muted);font-size:14px}
svg .paper{fill:#fff}
svg .ln{fill:none;stroke:#6b7177;stroke-width:.6px;vector-effect:non-scaling-stroke}
svg .tx{fill:#6b7177;font-family:Helvetica,Arial,sans-serif}
svg .im{fill:#e3e6e8;stroke:#9aa1a7;stroke-width:.6px;vector-effect:non-scaling-stroke}
svg line.rm{stroke:#c62828;stroke-width:2.4px;vector-effect:non-scaling-stroke}
svg line.ad{stroke:#1b7f3b;stroke-width:2.4px;vector-effect:non-scaling-stroke}
svg text.rm{fill:#c62828;font-weight:700;font-family:Helvetica,Arial,sans-serif}
svg text.ad{fill:#1b7f3b;font-weight:700;font-family:Helvetica,Arial,sans-serif}
svg rect.rm{fill:#fbe3e3;stroke:#c62828;stroke-width:2px;vector-effect:non-scaling-stroke}
svg rect.ad{fill:#e5f4ea;stroke:#1b7f3b;stroke-width:2px;vector-effect:non-scaling-stroke}
svg .tb{fill:none;stroke:#2563a8;stroke-width:1.2px;stroke-dasharray:6 4;vector-effect:non-scaling-stroke}
svg .cl{fill:none;stroke:#d97706;stroke-width:2px;stroke-dasharray:3 3;vector-effect:non-scaling-stroke}
.legend{display:flex;flex-wrap:wrap;gap:16px;font-size:13px;color:var(--muted);margin:8px 0 16px}
.sw{display:inline-block;width:18px;height:0;border-top:3px solid;vertical-align:middle;margin-right:6px}
.chg{margin:0 0 12px;font-size:14px;width:auto;min-width:50%}.chg td,.chg th{padding:4px 12px}
.del{color:#c62828;text-decoration:line-through}.ins{color:#1b7f3b}
.warn{background:#fff8e1;border:1px solid #f3d98b;border-radius:6px;padding:10px 14px;font-size:14px}
.muted{color:var(--muted)}
.scroll{overflow-x:auto}
footer{margin-top:40px;color:var(--muted);font-size:13px}
@media print{body{background:#fff}details.sheet{break-inside:avoid}}
"""


def _badge(status: str) -> str:
    return f'<span class="badge s-{status}">{html.escape(LABELS[status])}</span>'


def _anchor(index: int, diff: SheetDiff) -> str:
    return f"sheet-{index}-" + "".join(ch if ch.isalnum() else "-" for ch in diff.label)


def _sheet_section(index: int, diff: SheetDiff, region, info: dict) -> str:
    e = html.escape
    removed_ids = {id(c.element): "rm" for c in diff.changes if c.side == "removed"}
    added_ids = {id(c.element): "ad" for c in diff.changes if c.side == "added"}
    drawing = [c.element for c in diff.changes if c.zone == "drawing"]
    cluster = _bbox(drawing)

    def fig(sheet, ids, caption):
        if sheet is None:
            return f'<figure><figcaption>{e(caption)}</figcaption><div class="empty">not in this set</div></figure>'
        if diff.status == UNCHANGED:  # nothing to see: skip the drawing to keep large reports small
            return (f'<figure><figcaption>{e(caption)} - page {sheet.page.number}</figcaption>'
                    '<div class="empty">no differences: preview omitted</div></figure>')
        cap = f"{caption} - page {sheet.page.number}" + (f" - ID {sheet.sheet_id}" if sheet.sheet_id else " - no ID found")
        svg = render_svg(sheet.page, ids, region, cluster, cap)
        return f"<figure><figcaption>{e(cap)}</figcaption>{svg}</figure>"

    rows = ""
    if info["text_changes"]:
        cells = []
        for tc in info["text_changes"]:
            old = f'<span class="del">{e(tc["old"])}</span>' if tc["old"] is not None else '<span class="muted">-</span>'
            new = f'<span class="ins">{e(tc["new"])}</span>' if tc["new"] is not None else '<span class="muted">-</span>'
            zone = "title block" if tc["zone"] == "titleblock" else "drawing"
            cells.append(f"<tr><td>{zone}</td><td>{old}</td><td>&rarr;</td><td>{new}</td></tr>")
        rows = f'<div class="scroll"><table class="chg"><thead><tr><th>Zone</th><th>Old text</th><th></th><th>New text</th></tr></thead><tbody>{"".join(cells)}</tbody></table></div>'
    notes = "".join(f'<p class="warn">{e(n)}</p>' for n in info["notes"])
    counts = ""
    if diff.status in (DRAWING_CHANGED, TITLEBLOCK_ONLY):
        counts = f'<span class="muted">{info["drawing_changes"]} drawing / {info["titleblock_changes"]} title-block element(s) differ</span>'
    paired = f'<span class="muted">paired by {e(diff.how)}</span>' if diff.how != "-" else ""
    is_open = " open" if diff.status != UNCHANGED else ""
    anchor = _anchor(index, diff)
    return (
        f'<details class="sheet" id="{e(anchor)}"{is_open}><summary><h3>{e(diff.label)}</h3>{_badge(diff.status)}{counts}{paired}</summary>'
        f'<div class="body">{notes}{rows}<div class="pair">{fig(diff.old, removed_ids, "Old")}{fig(diff.new, added_ids, "New")}</div></div></details>'
    )


def to_html(cmp: Comparison, data: dict) -> str:
    e = html.escape
    counts = "".join(
        f'<li class="{f"s-{s}" if data["counts"][s] else "zero"}">{e(LABELS[s])}: <strong>{data["counts"][s]}</strong></li>'
        for s in STATUS_ORDER
    )
    rows = []
    for index, (d, info) in enumerate(zip(cmp.diffs, data["sheets"])):
        anchor = _anchor(index, d)
        rows.append(
            f'<tr><td><a href="#{e(anchor)}"><code>{e(d.label)}</code></a></td>'
            f'<td class="n">{info["old_page"] or "-"}</td><td class="n">{info["new_page"] or "-"}</td>'
            f"<td>{_badge(d.status)}</td>"
            f'<td class="n">{info["drawing_changes"]}</td><td class="n">{info["titleblock_changes"]}</td>'
            f"<td>{e(d.how)}</td></tr>"
        )
    warnings = "".join(f"<li>{e(w)}</li>" for w in data["warnings"])
    warn_html = f'<div class="warn"><strong>Warnings</strong><ul>{warnings}</ul></div>' if warnings else ""
    inputs = "".join(f"<tr><td>{e(i['role'])}</td><td><code>{e(i['path'])}</code></td><td><code>{e(i['sha256'])}</code></td></tr>"
                     for i in data["inputs"])
    meaning = "".join(f"<li>{_badge(s)} {e(MEANING[s])}</li>" for s in STATUS_ORDER)
    sections = "".join(_sheet_section(i, d, cmp.titleblock, info) for i, (d, info) in enumerate(zip(cmp.diffs, data["sheets"])))
    st = data["settings"]
    tb = ", ".join(f"{v:g}" for v in st["titleblock"])
    verdict = "No differences found." if data["identical"] else "Differences found: see the sheets below."
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SheetDelta report</title>
<style>{_CSS}</style>
</head>
<body>
<main>
<h1>Drawing revision comparison</h1>
<p class="sub">SheetDelta report - {e(verdict)}</p>
<ul class="counts" aria-label="Counts by status">{counts}</ul>
{warn_html}
<h2>Sheets</h2>
<div class="scroll"><table>
<thead><tr><th scope="col">Sheet</th><th scope="col" class="n">Old page</th><th scope="col" class="n">New page</th><th scope="col">Status</th>
<th scope="col" class="n">Changed elements, drawing</th><th scope="col" class="n">Changed elements, title block</th><th scope="col">Paired by</th></tr></thead>
<tbody>{''.join(rows)}</tbody>
</table></div>
<ul class="muted" style="font-size:13px;margin-top:12px">{meaning}</ul>
<h2>Side by side</h2>
<div class="legend">
<span><span class="sw" style="border-color:#c62828"></span>only in old (removed)</span>
<span><span class="sw" style="border-color:#1b7f3b"></span>only in new (added)</span>
<span><span class="sw" style="border-color:#2563a8;border-top-style:dashed"></span>title-block zone used for the split</span>
<span><span class="sw" style="border-color:#d97706;border-top-style:dotted"></span>area of drawing changes</span>
</div>
{sections}
<h2>Inputs and settings</h2>
<div class="scroll"><table>
<thead><tr><th scope="col">Role</th><th scope="col">Path</th><th scope="col">SHA-256</th></tr></thead>
<tbody>{inputs}</tbody>
</table></div>
<p class="muted" style="font-size:13px">Title-block zone (fractions x0, y0, x1, y1 from the lower-left corner): {e(tb)}. Tolerance: {st['tolerance_pt']:g} pt. Sheet ID pattern: <code>{e(st['id_pattern'])}</code>. Generated {e(data['generated_at'])}.</p>
<footer>Generated by SheetDelta {e(data['version'])} - offline, vector comparison. The rendering is a simplified preview built from the extracted lines and text, not a faithful print of the PDF.</footer>
</main>
</body>
</html>
"""
