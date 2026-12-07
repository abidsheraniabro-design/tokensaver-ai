"""Repository walking, ignore rules, hashing and safe text reads."""

from __future__ import annotations

import fnmatch
import hashlib
import os
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .config import Config
from .languages import IGNORED_FILENAMES, detect_language, is_binary_name


@dataclass(slots=True)
class FileEntry:
    path: Path
    rel: str
    size: int
    mtime_ns: int
    language: str
    content_hash: str = ""


def matches_any(rel: str, patterns: tuple[str, ...] | list[str]) -> bool:
    name = PurePosixPath(rel).name
    return any(
        fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(name, pattern)
        for pattern in patterns
    )


def scan_repository(root: str | Path, config: Config) -> list[FileEntry]:
    """Walk ``root`` and return the indexable files, sorted for determinism."""
    base = Path(root).resolve()
    entries: list[FileEntry] = []
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        current = Path(dirpath)
        dirnames[:] = sorted(
            name
            for name in dirnames
            if name not in config.ignore_dirs and not (current / name).is_symlink()
        )
        for filename in sorted(filenames):
            path = current / filename
            if path.is_symlink():
                continue
            rel = path.relative_to(base).as_posix()
            if filename in IGNORED_FILENAMES or is_binary_name(rel):
                continue
            if config.include_globs and not matches_any(rel, config.include_globs):
                continue
            if config.exclude_globs and matches_any(rel, config.exclude_globs):
                continue
            language = detect_language(rel)
            if language is None:
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            if stat.st_size > config.max_file_bytes:
                continue
            entries.append(
                FileEntry(
                    path=path,
                    rel=rel,
                    size=stat.st_size,
                    mtime_ns=stat.st_mtime_ns,
                    language=language,
                )
            )
    entries.sort(key=lambda entry: entry.rel)
    return entries


def hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def hash_file(path: str | Path, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def read_source(path: str | Path, max_bytes: int) -> tuple[str, str | None]:
    """Read a source file as text.

    Returns ``(text, error)``. ``error`` is a human-readable note when the file
    was skipped, truncated or decoded lossily; it is stored with the index so
    callers can see why a file may be incomplete.
    """
    try:
        raw = Path(path).read_bytes()
    except OSError as exc:
        return "", f"could not read file: {exc.__class__.__name__}"
    if len(raw) > max_bytes:
        return "", f"file is larger than max_file_bytes ({max_bytes})"
    if b"\x00" in raw[:8192]:
        return "", "file appears to contain binary data"
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return raw.decode(encoding), None
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace"), "decoded with replacement characters"
