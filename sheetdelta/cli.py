"""Command line interface: `sheetdelta compare`, `sheetdelta ids`, `sheetdelta demo`."""

from __future__ import annotations

import argparse
import logging
import re
import sys
from pathlib import Path

from . import __version__
from .compare import (DEFAULT_ID_PATTERN, DEFAULT_TITLEBLOCK, DEFAULT_TOLERANCE, MapError, build_sheets, compare,
                      load_map, parse_region)
from .extract import ExtractError, load_pdf
from .report import to_dict, to_html, to_json, to_text

EXIT_SAME, EXIT_DIFFERENT, EXIT_INPUT = 0, 1, 2  # 1 also when a sheet could not be fully read


def _region(text: str):
    try:
        return parse_region(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _pattern(text: str) -> str:
    try:
        re.compile(text)
    except re.error as exc:
        raise argparse.ArgumentTypeError(f"invalid regular expression: {exc}") from exc
    return text


def _tolerance(text: str) -> float:
    try:
        value = float(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("tolerance must be a number of points") from exc
    if not 0 <= value <= 20:
        raise argparse.ArgumentTypeError("tolerance must be between 0 and 20 points")
    return value


def run_compare(old, new, *, html_out=None, json_out=None, map_path=None, region=DEFAULT_TITLEBLOCK,
                id_pattern=DEFAULT_ID_PATTERN, tolerance=DEFAULT_TOLERANCE, base=None, stream=None) -> int:
    stream = stream or sys.stdout
    inputs = {Path(p).resolve() for p in (old, new, map_path) if p}
    outs = [o for o in (html_out, json_out) if o]
    for out in outs:
        if Path(out).resolve() in inputs:
            raise ExtractError(f"{out}: output path is an input file; choose a different path")
        if not Path(out).resolve().parent.is_dir():
            raise ExtractError(f"{out}: folder does not exist")
    if len({Path(o).resolve() for o in outs}) != len(outs):
        raise ExtractError("--html and --json must be different files")
    mapping = load_map(map_path) if map_path else None
    cmp = compare(load_pdf(old), load_pdf(new), region=region, id_pattern=id_pattern,
                  tolerance=tolerance, mapping=mapping)
    data = to_dict(cmp, old, new, map_path, base=base)
    if html_out:
        Path(html_out).write_text(to_html(cmp, data), encoding="utf-8")
    if json_out:
        Path(json_out).write_text(to_json(data), encoding="utf-8")
    stream.write(to_text(data))
    if html_out:
        stream.write(f"HTML report: {html_out}\n")
    if json_out:
        stream.write(f"JSON report: {json_out}\n")
    return EXIT_SAME if cmp.identical else EXIT_DIFFERENT


def run_ids(pdf, region=DEFAULT_TITLEBLOCK, id_pattern=DEFAULT_ID_PATTERN, stream=None) -> int:
    stream = stream or sys.stdout
    for sheet in build_sheets(load_pdf(pdf), region, re.compile(id_pattern)):
        stream.write(f"#{sheet.page.number}\t{sheet.sheet_id or '-'}\t({sheet.id_where})\n")
    return EXIT_SAME


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sheetdelta",
        description="Compare two revisions of a PDF drawing set sheet by sheet. Offline; never modifies the PDFs.",
    )
    parser.add_argument("--version", action="version", version=f"sheetdelta {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p):
        p.add_argument("--titleblock", type=_region, default=DEFAULT_TITLEBLOCK, metavar="X0,Y0,X1,Y1",
                       help="title-block zone as page fractions from the lower-left corner (default %(default)s)")
        p.add_argument("--id-pattern", type=_pattern, default=DEFAULT_ID_PATTERN,
                       help="regular expression for sheet IDs (default matches A-101, ST02, E3.01)")

    cmp = sub.add_parser("compare", help="compare OLD.pdf with NEW.pdf")
    cmp.add_argument("old", help="previous revision of the set (PDF)")
    cmp.add_argument("new", help="new revision of the set (PDF)")
    cmp.add_argument("--map", help="CSV 'old,new' pairing sheets by ID or #page, overriding automatic pairing")
    cmp.add_argument("--tolerance", type=_tolerance, default=DEFAULT_TOLERANCE, help="coordinate tolerance in points (default %(default)s)")
    cmp.add_argument("--html", help="write the side-by-side HTML report here")
    cmp.add_argument("--json", help="write a JSON report here")
    common(cmp)

    ids = sub.add_parser("ids", help="list the sheet ID detected on every page (useful to write a map)")
    ids.add_argument("pdf")
    common(ids)

    demo = sub.add_parser("demo", help="generate the fictitious drawing sets and compare them")
    demo.add_argument("--out", required=True, help="output folder (created if missing; must be empty if it exists)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.getLogger("pypdf").setLevel(logging.ERROR)  # malformed-PDF chatter; real failures are raised
    try:
        if args.command == "compare":
            for p in (args.old, args.new):
                if not Path(p).is_file():
                    raise ExtractError(f"{p}: no such file")
            return run_compare(args.old, args.new, html_out=args.html, json_out=args.json, map_path=args.map,
                               region=args.titleblock, id_pattern=args.id_pattern, tolerance=args.tolerance,
                               base=Path.cwd())
        if args.command == "ids":
            if not Path(args.pdf).is_file():
                raise ExtractError(f"{args.pdf}: no such file")
            return run_ids(args.pdf, args.titleblock, args.id_pattern)
        from .demo import run_demo
        return run_demo(Path(args.out))
    except (ExtractError, MapError, OSError) as exc:
        print(f"sheetdelta: error: {exc}", file=sys.stderr)
        return EXIT_INPUT
    except Exception as exc:  # last resort: exit 1 means "differences found", so never let a crash look like it
        print(f"sheetdelta: internal error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_INPUT
