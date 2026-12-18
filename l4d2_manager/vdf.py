"""KeyValues (VDF) parsing for addoninfo.txt and addonlist.txt."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Iterable

from .models import atomic_write_bytes

Pair = tuple[str, Any]


class VDFError(Exception):
    pass


# ----------------------------------------------------------------- tokenizer
def _tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c in " \t\r\n":
            i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            j = text.find("\n", i)
            i = n if j < 0 else j + 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c in "{}":
            tokens.append(c)
            i += 1
            continue
        if c == '"':
            i += 1
            out = []
            while i < n:
                ch = text[i]
                if ch == "\\" and i + 1 < n:
                    nxt = text[i + 1]
                    if nxt in ('"', "\\"):
                        out.append(nxt)
                        i += 2
                        continue
                    if nxt == "n":
                        out.append("\n")
                        i += 2
                        continue
                    if nxt == "t":
                        out.append("\t")
                        i += 2
                        continue
                if ch == '"':
                    i += 1
                    break
                out.append(ch)
                i += 1
            tokens.append("".join(out))
            continue
        # bare token
        j = i
        while j < n and text[j] not in ' \t\r\n{}"':
            if text[j] == "/" and j + 1 < n and text[j + 1] == "/":
                break
            j += 1
        tokens.append(text[i:j])
        i = j
    return tokens


def parse_vdf(text: str) -> list[Pair]:
    """Parse text into top-level [(key, value_or_pairs), ...]."""
    tokens = _tokenize(text)
    pos = 0
    n = len(tokens)

    def parse_pairs(stop_at_brace: bool) -> list[Pair]:
        nonlocal pos
        pairs: list[Pair] = []
        while pos < n:
            tok = tokens[pos]
            if tok == "}":
                if stop_at_brace:
                    pos += 1
                    return pairs
                raise VDFError("多余的 '}'")
            if tok == "{":
                raise VDFError("意外的 '{'")
            key = tok
            pos += 1
            if pos >= n:
                raise VDFError(f"键 {key!r} 缺少值")
            if tokens[pos] == "{":
                pos += 1
                val = parse_pairs(True)
            elif tokens[pos] == "}":
                raise VDFError(f"键 {key!r} 缺少值")
            else:
                val = tokens[pos]
                pos += 1
            pairs.append((key, val))
        if stop_at_brace:
            raise VDFError("缺少 '}'")
        return pairs

    pairs = parse_pairs(False)
    return pairs


def parse_vdf_dict(text: str) -> dict[str, Any]:
    """Parse and unwrap a single root block (e.g. "AddonInfo" { ... })."""
    pairs = parse_vdf(text)
    if len(pairs) == 1 and isinstance(pairs[0][1], list):
        pairs = pairs[0][1]
    out: dict[str, Any] = {}
    for k, v in pairs:
        out.setdefault(k.lower(), v)
    return out


def parse_addoninfo(text: str) -> dict[str, str]:
    """Return lower-cased addoninfo fields (title, author, description...)."""
    try:
        d = parse_vdf_dict(text)
    except VDFError:
        # Fallback: tolerant regex line parser
        d = {}
        for line in text.splitlines():
            m = re.match(r'\s*"?([A-Za-z0-9_]+)"?\s+"([^"]*)"', line)
            if m:
                d.setdefault(m.group(1).lower(), m.group(2))
    out: dict[str, str] = {}
    for k, v in d.items():
        if isinstance(v, str):
            out[k] = v.strip()
        elif isinstance(v, list):
            out[k] = ", ".join(str(x) for _, x in v)
    return out


# ----------------------------------------------------------------- addonlist
_ENTRY_RE = re.compile(
    r'^(\s*)"((?:[^"\\]|\\.)*)"(\s*)"((?:[^"\\]|\\.)*)"(\s*(?://.*)?)$'
)


def _escape_key(key: str) -> str:
    return key.replace("\\", "\\\\").replace('"', '\\"')


class AddonList:
    """Line-preserving reader/writer for left4dead2/addonlist.txt.

    The game stores enable state as "key" "1"/"0" inside an AddonList block.
    Keys use backslashes relative to addons/ (e.g. workshop\\123.vpk, foo.vpk).
    """

    def __init__(self, path: str):
        self.path = path
        self.encoding = "gbk"
        self.newline = "\r\n"
        self.exists = os.path.isfile(path)
        self.lines: list[str] = []
        self.values: dict[str, str] = {}
        self._line_of: dict[str, int] = {}
        self._load()

    def _detect_encoding(self, raw: bytes) -> str:
        if raw.startswith(b"\xef\xbb\xbf"):
            return "utf-8-sig"
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return "gbk"
        return "utf-8" if any(ord(ch) > 127 for ch in text) else "gbk"

    def _load(self) -> None:
        if not self.exists:
            self.lines = ['"AddonList"', "{", "}", ""]
            self.newline = "\r\n"
            return
        try:
            with open(self.path, "rb") as f:
                raw = f.read()
        except OSError as exc:
            raise VDFError(f"无法读取 addonlist.txt: {exc}") from exc
        self.encoding = self._detect_encoding(raw)
        text = raw.decode(self.encoding, "replace")
        if "\r\n" in text:
            self.newline = "\r\n"
        elif "\n" in text:
            self.newline = "\n"
        self.lines = text.splitlines(keepends=True)
        if self.lines and not self.lines[-1].endswith(("\n", "\r")):
            self.lines[-1] += self.newline
        for idx, line in enumerate(self.lines):
            m = _ENTRY_RE.match(line.rstrip("\r\n"))
            if not m:
                continue
            key = m.group(2).replace("\\\\", "\\").replace('\\"', '"')
            low = key.lower()
            self.values[low] = m.group(4)
            self._line_of[low] = idx

    @staticmethod
    def canon(rel: str) -> str:
        return rel.replace("/", "\\").lstrip("\\")

    def state_of(self, rel: str) -> str | None:
        return self.values.get(self.canon(rel).lower())

    def is_enabled(self, rel: str) -> bool:
        return (self.state_of(rel) or "").strip() == "1"

    def entries(self) -> list[tuple[str, str]]:
        out = []
        for idx in sorted(self._line_of.values()):
            m = _ENTRY_RE.match(self.lines[idx].rstrip("\r\n"))
            if m:
                out.append(
                    (
                        m.group(2).replace("\\\\", "\\").replace('\\"', '"'),
                        m.group(4),
                    )
                )
        return out

    def set(self, rel: str, enabled: bool) -> None:
        key = self.canon(rel)
        low = key.lower()
        value = "1" if enabled else "0"
        if low in self._line_of:
            idx = self._line_of[low]
            body = self.lines[idx].rstrip("\r\n")
            m = _ENTRY_RE.match(body)
            if m:
                self.lines[idx] = (
                    f'{m.group(1)}"{m.group(2)}"{m.group(3)}"{value}"'
                    f"{m.group(5)}{self.newline}"
                )
                self.values[low] = value
                return
        # append before closing brace
        insert_at = len(self.lines)
        for idx in range(len(self.lines) - 1, -1, -1):
            if self.lines[idx].strip().startswith("}"):
                insert_at = idx
                break
        new_line = f'\t"{_escape_key(key)}"\t\t"{value}"{self.newline}'
        self.lines.insert(insert_at, new_line)
        for k, idx in list(self._line_of.items()):
            if idx >= insert_at:
                self._line_of[k] = idx + 1
        self._line_of[low] = insert_at
        self.values[low] = value

    def apply_entries(self, ordered: Iterable[tuple[str, bool]]) -> None:
        """Set states and reorder these keys among their existing line slots."""
        ordered = [(self.canon(k), bool(en)) for k, en in ordered]
        for key, en in ordered:
            self.set(key, en)
        # ensure all keys exist
        lows = [k.lower() for k, _ in ordered]
        slots = sorted(self._line_of[low] for low in lows if low in self._line_of)
        if len(slots) != len(lows):
            return
        new_lines = []
        for key, en in ordered:
            low = key.lower()
            old_idx = self._line_of[low]
            body = self.lines[old_idx].rstrip("\r\n")
            m = _ENTRY_RE.match(body)
            if m:
                val = "1" if en else "0"
                new_lines.append(
                    f'{m.group(1)}"{m.group(2)}"{m.group(3)}"{val}"{m.group(5)}{self.newline}'
                )
            else:
                new_lines.append(self.lines[old_idx])
        for slot, line in zip(slots, new_lines):
            self.lines[slot] = line
        # rebuild line map
        self._line_of.clear()
        self.values.clear()
        for idx, line in enumerate(self.lines):
            m = _ENTRY_RE.match(line.rstrip("\r\n"))
            if m:
                key = m.group(2).replace("\\\\", "\\").replace('\\"', '"')
                low = key.lower()
                self.values[low] = m.group(4)
                self._line_of.setdefault(low, idx)

    def save(self) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        text = "".join(self.lines)
        if not text.endswith(("\n", "\r")):
            text += self.newline
        try:
            data = text.encode(self.encoding)
        except UnicodeEncodeError:
            self.encoding = "utf-8"
            data = text.encode("utf-8")
        atomic_write_bytes(Path(self.path), data)
