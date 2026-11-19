"""Safe file helpers: atomic writes, hashing, one-agent-at-a-time lock. Works on Windows and Linux."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import stat
import sys
import time
import uuid
from pathlib import Path
from typing import Iterable

import yaml


def _replace_with_retry(tmp: Path, target: Path, attempts: int = 20) -> None:
    # On Windows, antivirus or an open Excel window can hold the target for a moment.
    for i in range(attempts):
        try:
            os.replace(tmp, target)
            return
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(0.25 * (i + 1))


def _open_temp(path: Path):
    """A new temp file next to the target (same folder, so the swap is atomic and stays inside the data folder).
    Its name is unique to this call, so two threads or processes writing the same file never share one.
    The name has a fixed short length (13 characters), so a long target name never makes the temp path
    too long for the disk (255-character names) or for Windows (260-character paths)."""
    while True:
        tmp = path.with_name(f".{uuid.uuid4().hex[:8]}.tmp")
        try:
            return tmp, open(tmp, "xb")
        except FileExistsError:
            continue


# The name _open_temp gives its temp files. Only files named exactly like this are ever cleaned up.
_TEMP_NAME = re.compile(r"\.[0-9a-f]{8}\.tmp")
# Windows reparse tags with this bit stand for another file or folder (symbolic links, junctions); others, such
# as OneDrive's cloud files, are ordinary folders.
_NAME_SURROGATE = 0x20000000


def _is_link(path: str) -> bool:
    """A symbolic link or a Windows junction (folder link), on every Python version. os.walk's followlinks=False
    skips symbolic links only, and os.path.isjunction exists only from Python 3.12. Can't tell: treated as a link."""
    try:
        st = os.lstat(path)
    except OSError:
        return True
    if stat.S_ISLNK(st.st_mode):
        return True
    if getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
        tag = getattr(st, "st_reparse_tag", None)
        return tag is None or bool(tag & _NAME_SURROGATE)
    return False


def remove_stale_temp_files(root: Path, older_than_s: float = 86400) -> int:
    """Delete temp files ('.1a2b3c4d.tmp') that a crash or power cut left behind in `root` and its subfolders,
    if they are older than `older_than_s` seconds (a write in progress is never that old). Nothing else is
    touched: no other names, no links, no folders outside `root` (symbolic links and junctions are never
    entered). Errors are skipped. Returns how many it deleted."""
    root = Path(root)
    cutoff = time.time() - older_than_s
    removed = 0
    for folder, subdirs, names in os.walk(root, onerror=lambda e: None, followlinks=False):
        subdirs[:] = [d for d in subdirs if not _is_link(os.path.join(folder, d))]
        for name in names:
            if not _TEMP_NAME.fullmatch(name):
                continue
            p = os.path.join(folder, name)
            try:
                st = os.lstat(p)
                if not stat.S_ISREG(st.st_mode) or st.st_mtime > cutoff:
                    continue
                os.unlink(p)
                removed += 1
            except OSError:
                continue
    return removed


def _write_via_temp(path: Path, write) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp, fh = _open_temp(path)
    try:
        with fh:
            write(fh)
            fh.flush()
            os.fsync(fh.fileno())
        _replace_with_retry(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write to a temp file, flush to disk, then swap it in. A power cut never leaves half a file."""
    _write_via_temp(path, lambda fh: fh.write(data))


def atomic_copy_file(src: Path, target: Path) -> None:
    """Copy a file the same safe way (temp file next to the target, flushed to disk, then swapped in)."""
    with open(src, "rb") as fin:
        _write_via_temp(target, lambda fh: shutil.copyfileobj(fin, fh, 1 << 20))


def atomic_write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    atomic_write_bytes(path, text.encode(encoding))


def atomic_write_json(path: Path, obj) -> None:
    atomic_write_text(path, json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=False) + "\n")


def atomic_write_yaml(path: Path, obj) -> None:
    atomic_write_text(path, yaml.safe_dump(obj, allow_unicode=True, sort_keys=False, width=1000))


def atomic_write_csv(path: Path, header: list[str], rows: Iterable[Iterable]) -> None:
    """CSV with a BOM so Excel on Windows shows non-English text correctly."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow(["" if v is None else v for v in row])
    atomic_write_text(path, buf.getvalue(), encoding="utf-8-sig")


_READ_RETRY_S = (0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.5, 0.5)   # about 1.7 s in all


def _read_text(path: Path, encoding: str, newline: str | None = None) -> str:
    """Read a whole text file. On Windows, opening a file at the very moment another thread or process swaps in
    its new version (atomic writes) can fail with PermissionError for a moment; that is tried again briefly.
    (Linux never refuses here.) A file that is gone raises FileNotFoundError as usual."""
    for wait in (*_READ_RETRY_S, None):
        try:
            with open(path, "r", encoding=encoding, newline=newline) as fh:
                return fh.read()
        except PermissionError:
            if wait is None or path.is_dir():
                raise
            time.sleep(wait)
    raise AssertionError("unreachable")


def read_json(path: Path, default=None):
    path = Path(path)
    try:
        text = _read_text(path, "utf-8")
    except FileNotFoundError:
        return default
    return json.loads(text)


def read_yaml(path: Path, default=None):
    path = Path(path)
    try:
        text = _read_text(path, "utf-8-sig")
    except FileNotFoundError:
        return default
    data = yaml.safe_load(text)
    return default if data is None else data


def read_csv_dicts(path: Path) -> list[dict]:
    path = Path(path)
    try:
        text = _read_text(path, "utf-8-sig", newline="")
    except FileNotFoundError:
        return []
    return list(csv.DictReader(io.StringIO(text, newline="")))


def append_csv_row(path: Path, header: list[str], row: list) -> None:
    """Append one row, writing the header first if the file is new. Rewrites atomically."""
    path = Path(path)
    existing = ""
    if path.exists():
        with open(path, "r", encoding="utf-8-sig", newline="") as fh:
            existing = fh.read()
    buf = io.StringIO()
    if not existing.strip():
        csv.writer(buf, lineterminator="\n").writerow(header)
    else:
        buf.write(existing if existing.endswith("\n") else existing + "\n")
    csv.writer(buf, lineterminator="\n").writerow(["" if v is None else v for v in row])
    atomic_write_text(path, buf.getvalue(), encoding="utf-8-sig")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_obj(obj) -> str:
    return sha256_text(json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def hash_paths(paths: Iterable[Path], base: Path | None = None) -> str:
    """One fingerprint for a set of files (names + contents). Missing files count as empty."""
    parts = []
    for p in sorted(Path(x) for x in paths):
        name = str(p.relative_to(base)) if base else p.name
        digest = sha256_file(p) if p.exists() else "missing"
        parts.append(f"{name.replace(os.sep, '/')}:{digest}")
    return sha256_text("\n".join(parts))


class AlreadyRunning(Exception):
    """Another copy of the agent holds the lock."""


class SingleInstanceLock:
    """Exclusive lock on a file. The operating system releases it if the process dies."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._fh = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+b")
        try:
            if sys.platform == "win32":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            fh.close()
            raise AlreadyRunning(f"Another amazon_agent run is active (lock: {self.path}).") from exc
        fh.seek(0)
        fh.truncate()
        fh.write(f"{os.getpid()}\n".encode())
        fh.flush()
        self._fh = fh
        return self

    def __exit__(self, *exc):
        if self._fh is None:
            return False
        try:
            if sys.platform == "win32":
                import msvcrt

                self._fh.seek(0)
                try:
                    msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            else:
                import fcntl

                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        finally:
            self._fh.close()
            self._fh = None
        return False
