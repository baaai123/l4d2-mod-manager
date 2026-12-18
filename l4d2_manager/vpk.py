"""VPK v1/v2 directory reader (and minimal v1 writer for tests/repacks).

Only the un-compressed directory tree is parsed for indexing; file bytes are
read on demand via :meth:`VPK.read_entry`.
"""
from __future__ import annotations

import os
import re
import struct
import zlib
from dataclasses import dataclass
from typing import Iterable

from .constants import META_WHITELIST

VPK_SIGNATURE = 0x55AA1234
INLINE_ARCHIVE = 0x7FFF

# Addon metadata lives in almost every VPK at the root; never treat it as an
# asset conflict (or every addon conflicts with every other addon).
METADATA_FILES: frozenset[str] = META_WHITELIST


class VPKError(Exception):
    """Raised for malformed or unsupported VPK files."""


def normalize_path(path: str) -> str:
    """Game-relative path: forward slashes, no leading slash, no './'."""
    p = path.replace("\\", "/")
    p = re.sub(r"/+", "/", p)
    while p.startswith("./"):
        p = p[2:]
    return p.lstrip("/")


def is_metadata_path(path: str) -> bool:
    """True only for root-level addon metadata files."""
    p = normalize_path(path).lower()
    return "/" not in p and p in METADATA_FILES


@dataclass(frozen=True)
class VPKEntry:
    path: str
    crc: int
    preload_bytes: int
    archive_index: int
    offset: int
    length: int
    preload_data: bytes = b""

    @property
    def size(self) -> int:
        return self.preload_bytes + self.length

    @property
    def normalized(self) -> str:
        return normalize_path(self.path)


class VPK:
    """Read-only view of a VPK directory."""

    def __init__(self, path: str | os.PathLike[str]):
        self.path = os.fspath(path)
        self.version = 0
        self.header_size = 12
        self.tree_size = 0
        self.data_base = 0
        self.entries: list[VPKEntry] = []
        self._by_lower: dict[str, VPKEntry] = {}
        self._archive_cache: dict[int, tuple[str, int]] = {}
        self._parse()

    # ------------------------------------------------------------------ parse
    def _read_cstr(self, f) -> bytes:
        out = bytearray()
        while True:
            b = f.read(1)
            if not b:
                raise VPKError(f"{self.path}: unexpected EOF in directory tree")
            if b == b"\x00":
                return bytes(out)
            out += b

    def _parse(self) -> None:
        try:
            f = open(self.path, "rb")
        except OSError as exc:
            raise VPKError(f"无法打开 VPK: {self.path}: {exc}") from exc
        with f:
            head = f.read(12)
            if len(head) < 12:
                raise VPKError(f"{self.path}: 文件过短")
            sig, version, tree_size = struct.unpack("<III", head)
            if sig != VPK_SIGNATURE:
                raise VPKError(f"{self.path}: 不是 VPK 文件")
            if version not in (1, 2):
                raise VPKError(f"{self.path}: 不支持的 VPK 版本 {version}")
            self.version = version
            self.tree_size = tree_size
            if version == 1:
                self.header_size = 12
                self.data_base = 12 + tree_size
            else:
                extra = f.read(16)
                if len(extra) < 16:
                    raise VPKError(f"{self.path}: VPK v2 头不完整")
                data_sec, arch_md5, other_md5, sig_sec = struct.unpack("<IIII", extra)
                self.header_size = 28
                # v2 layout: header | tree | archive md5 | other md5 | signature | data
                self.data_base = 28 + tree_size + arch_md5 + other_md5 + sig_sec
            tree_end = self.header_size + tree_size

            while True:
                ext_b = self._read_cstr(f)
                if not ext_b:
                    break
                ext = ext_b.decode("utf-8", "replace")
                while True:
                    path_b = self._read_cstr(f)
                    if not path_b:
                        break
                    dir_path = path_b.decode("utf-8", "replace")
                    if dir_path == " ":
                        dir_path = ""
                    while True:
                        name_b = self._read_cstr(f)
                        if not name_b:
                            break
                        name = name_b.decode("utf-8", "replace")
                        buf = f.read(16)
                        if len(buf) < 16:
                            raise VPKError(f"{self.path}: 目录项不完整 ({name})")
                        crc, preload, arch, off, ln = struct.unpack("<IHHII", buf)
                        if version == 1:
                            term = f.read(2)
                            if len(term) < 2:
                                raise VPKError(f"{self.path}: 目录项缺少终止符")
                        preload_data = b""
                        if preload:
                            preload_data = f.read(preload)
                            if len(preload_data) < preload:
                                raise VPKError(f"{self.path}: preload 数据不完整")
                        parts = [dir_path] if dir_path else []
                        parts.append(f"{name}.{ext}" if ext else name)
                        full = normalize_path("/".join(parts))
                        entry = VPKEntry(
                            path=full,
                            crc=crc,
                            preload_bytes=preload,
                            archive_index=arch,
                            offset=off,
                            length=ln,
                            preload_data=preload_data,
                        )
                        self.entries.append(entry)
                        self._by_lower.setdefault(full.lower(), entry)
                # path terminator consumed above
            # bound tree_end sanity
            if f.tell() > tree_end + 64:
                # Some VPKs have padding, not an error
                pass

    # ------------------------------------------------------------------ query
    def __len__(self) -> int:
        return len(self.entries)

    def iter_entries(self) -> Iterable[VPKEntry]:
        return iter(self.entries)

    def find(self, path: str) -> VPKEntry | None:
        return self._by_lower.get(normalize_path(path).lower())

    def has(self, path: str) -> bool:
        return normalize_path(path).lower() in self._by_lower

    def asset_entries(self) -> list[VPKEntry]:
        """Entries excluding root addon metadata files."""
        return [e for e in self.entries if not is_metadata_path(e.path)]

    # ------------------------------------------------------------------- read
    def _external_base(self, archive_index: int) -> str | None:
        """Return directory prefix for external archive, or None if missing."""
        if archive_index in self._archive_cache:
            return self._archive_cache[archive_index][0]
        parent = os.path.dirname(self.path)
        stem = os.path.splitext(os.path.basename(self.path))[0]
        if stem.lower().endswith("_dir"):
            stem = stem[:-4]
        candidate = os.path.join(parent, f"{stem}_{archive_index:03d}.vpk")
        if os.path.isfile(candidate):
            self._archive_cache[archive_index] = (candidate, 0)
            return candidate
        # Some multi-part VPKs share stem without _dir
        stem2 = os.path.splitext(os.path.basename(self.path))[0]
        candidate2 = os.path.join(parent, f"{stem2}_{archive_index:03d}.vpk")
        if os.path.isfile(candidate2):
            self._archive_cache[archive_index] = (candidate2, 0)
            return candidate2
        return None

    def read_entry(self, entry: VPKEntry | str) -> bytes:
        if isinstance(entry, str):
            found = self.find(entry)
            if found is None:
                raise KeyError(f"VPK 内不存在: {entry}")
            entry = found
        if entry.archive_index == INLINE_ARCHIVE:
            inline = True
            ext_path = None
        else:
            # Multi-part VPKs use index 0 for pak01_000.vpk, so always try the
            # external archive first; only some repacked single-file VPKs use
            # archive index 0 for inline data with no _000 companion.
            ext_path = self._external_base(entry.archive_index)
            inline = ext_path is None and entry.archive_index == 0
            if ext_path is None and not inline:
                raise VPKError(f"{self.path}: 缺少外部数据包 {entry.archive_index:03d}")
        data = bytearray(entry.preload_data)
        if entry.length:
            if inline:
                with open(self.path, "rb") as f:
                    f.seek(self.data_base + entry.offset)
                    chunk = f.read(entry.length)
            else:
                with open(ext_path, "rb") as f:
                    f.seek(entry.offset)
                    chunk = f.read(entry.length)
            if len(chunk) != entry.length:
                raise VPKError(f"{self.path}: 读取 {entry.path} 数据不完整")
            data += chunk
        return bytes(data)

    def read(self, path: str) -> bytes:
        return self.read_entry(path)

    def read_metadata_text(self, name: str = "addoninfo.txt") -> str | None:
        entry = self.find(name)
        if entry is None:
            return None
        raw = self.read_entry(entry)
        return decode_text(raw)

    def list_paths(self, include_metadata: bool = True) -> list[str]:
        if include_metadata:
            return [e.normalized for e in self.entries]
        return [e.normalized for e in self.entries if not is_metadata_path(e.path)]


def decode_text(raw: bytes) -> str:
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig", "replace")
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    for enc in ("utf-8", "gbk", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


# --------------------------------------------------------------------- writer
def write_vpk(path: str, files: dict[str, bytes]) -> None:
    """Write a single-file VPK v1 from {relative/path: bytes} (used for tests)."""
    # group ext -> dir -> name -> (crc, data)
    tree: dict[str, dict[str, dict[str, tuple[int, bytes]]]] = {}
    for rel, data in files.items():
        rel = normalize_path(rel)
        if "/" in rel:
            dir_path, base = rel.rsplit("/", 1)
        else:
            dir_path, base = "", rel
        if "." in base:
            name, ext = base.rsplit(".", 1)
        else:
            name, ext = base, ""
        tree.setdefault(ext, {}).setdefault(dir_path, {})[name] = (
            zlib.crc32(data) & 0xFFFFFFFF,
            data,
        )

    tree_buf = bytearray()

    def wstr(s: str) -> None:
        tree_buf.extend(s.encode("utf-8"))
        tree_buf.append(0)

    data_buf = bytearray()
    for ext in sorted(tree):
        wstr(ext)
        for dir_path in sorted(tree[ext]):
            wstr(dir_path if dir_path else " ")
            for name in sorted(tree[ext][dir_path]):
                crc, data = tree[ext][dir_path][name]
                wstr(name)
                off = len(data_buf)
                data_buf.extend(data)
                tree_buf.extend(
                    struct.pack("<IHHII", crc, 0, INLINE_ARCHIVE, off, len(data))
                )
                tree_buf.extend(b"\xff\xff")
            wstr("")
        wstr("")
    wstr("")

    header = struct.pack("<III", VPK_SIGNATURE, 1, len(tree_buf))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as f:
        f.write(header)
        f.write(tree_buf)
        f.write(data_buf)
