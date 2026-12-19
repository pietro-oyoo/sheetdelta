"""Turn PDF string operands into Unicode text.

Uses the font's /ToUnicode CMap when present (bfchar and bfrange), otherwise
decodes single-byte fonts as Windows-1252, which covers the standard 14 fonts
and most CAD exports. Composite fonts without a ToUnicode map cannot be decoded
and yield U+FFFD.
"""

from __future__ import annotations

import re

_HEX = re.compile(rb"<([0-9A-Fa-f\s]*)>")


def _hex(token: bytes) -> bytes:
    return bytes.fromhex(re.sub(rb"\s", b"", token).decode("ascii"))


def _utf16(data: bytes) -> str:
    if len(data) % 2:
        data = b"\x00" + data
    return data.decode("utf-16-be", errors="replace")


def parse_cmap(data: bytes) -> tuple[dict[bytes, str], set[int]]:
    """Return (code -> text, code byte lengths seen)."""
    mapping: dict[bytes, str] = {}
    lengths: set[int] = set()
    for block in re.finditer(rb"beginbfchar(.*?)endbfchar", data, re.S):
        tokens = _HEX.findall(block.group(1))
        for src, dst in zip(tokens[0::2], tokens[1::2]):
            code = _hex(src)
            mapping[code] = _utf16(_hex(dst))
            lengths.add(len(code))
    for block in re.finditer(rb"beginbfrange(.*?)endbfrange", data, re.S):
        body = block.group(1)
        for m in re.finditer(rb"<([0-9A-Fa-f\s]+)>\s*<([0-9A-Fa-f\s]+)>\s*(<[0-9A-Fa-f\s]*>|\[[^\]]*\])", body):
            lo, hi = _hex(m.group(1)), _hex(m.group(2))
            width = len(lo)
            lengths.add(width)
            start, end = int.from_bytes(lo, "big"), int.from_bytes(hi, "big")
            if end - start > 65535:
                continue
            target = m.group(3)
            if target.startswith(b"["):
                for offset, dst in enumerate(_HEX.findall(target)):
                    if start + offset > end:
                        break
                    mapping[(start + offset).to_bytes(width, "big")] = _utf16(_hex(dst))
            else:
                base = _hex(target[1:-1])
                base_int = int.from_bytes(base, "big") if base else 0
                for offset in range(end - start + 1):
                    value = (base_int + offset).to_bytes(max(len(base), 2), "big")
                    mapping[(start + offset).to_bytes(width, "big")] = _utf16(value)
    return mapping, lengths


class FontDecoder:
    def __init__(self, font) -> None:
        self.mapping: dict[bytes, str] = {}
        subtype = font.get("/Subtype") if font is not None else None
        self.width = 2 if subtype == "/Type0" else 1
        self.composite = subtype == "/Type0"
        to_unicode = font.get("/ToUnicode") if font is not None else None
        if to_unicode is not None:
            try:
                mapping, lengths = parse_cmap(to_unicode.get_object().get_data())
                self.mapping = mapping
                if len(lengths) == 1:
                    self.width = lengths.pop()
            except Exception:
                self.mapping = {}

    def decode(self, raw: bytes) -> str:
        if not self.mapping:
            if self.composite:
                return "\ufffd" * (len(raw) // 2)
            return raw.decode("cp1252", errors="replace")
        out = []
        w = self.width
        for i in range(0, len(raw) - w + 1, w):
            code = raw[i:i + w]
            text = self.mapping.get(code)
            if text is None:
                text = code.decode("cp1252", errors="replace") if w == 1 else "\ufffd"
            out.append(text)
        return "".join(out)


def raw_bytes(operand) -> bytes:
    if hasattr(operand, "get_original_bytes"):
        return operand.get_original_bytes()
    if isinstance(operand, (bytes, bytearray)):
        return bytes(operand)
    return str(operand).encode("latin-1", errors="replace")
