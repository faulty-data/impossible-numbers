"""A fingerprint of the checker's code, so a frozen record can pin the code as well as the thresholds."""
from __future__ import annotations

import hashlib
from pathlib import Path

from . import __version__


def fingerprint_of(pkg_dir: Path) -> str:
    pkg_dir = Path(pkg_dir)
    rels = sorted((p.relative_to(pkg_dir).as_posix(), p) for p in pkg_dir.rglob("*.py") if p.is_file())
    h = hashlib.sha256()
    for rel, p in rels:
        h.update(rel.encode("utf-8") + b"\0")
        h.update(p.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def checker_fingerprint() -> str:
    return f"{__version__}+{fingerprint_of(Path(__file__).resolve().parent)}"
