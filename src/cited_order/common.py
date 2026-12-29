"""What both commands use: where a record is kept, and which papers were already tried."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from .counts import normal_doi

PROTOCOL = Path(__file__).resolve().parents[2] / "protocol" / "protocol.toml"
FOLDER = "cited-order"                           # beside the seeded file


class DrawError(Exception):
    pass


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line.strip()]


def _check_home(seeded: Path, name: str) -> None:
    """A record sits beside the seeded file, so that file must be the pool's own and not a copy. A copy is byte for
    byte the same, so its checksum cannot tell; this looks at where it is instead. Refused: a batch folder (by its
    corpus.json, its files, or a register beside it that names it), and a second record of the pool in any folder
    next to this one. A copy taken somewhere else altogether is not seen."""
    folder = seeded.parent
    if (folder / "corpus.json").exists():
        corpus = json.loads((folder / "corpus.json").read_text(encoding="utf-8"))
        if "batch_size" in corpus:
            raise DrawError("--seeded is in a batch folder; give the file in the pool's own folder")
        if corpus.get("sample_sha256") != _sha(seeded.read_bytes()):
            raise DrawError("--seeded is not the sample that this folder's corpus.json records")
    elif any((folder / x).exists() for x in ("papers.jsonl", "downloads", "pdf")):
        raise DrawError("--seeded is in a batch folder; give the file in the pool's own folder")
    for other in folder.parent.iterdir():
        if other == folder or not other.is_dir():
            continue
        if (other / FOLDER / f"order-{name}.json").exists():
            raise DrawError(f"{name} already has a record, in the folder {other.name}; counts are not read twice")
        register = other / "batches-drawn.jsonl"
        if register.exists() and any(Path(e["path"]).resolve() == folder for e in _jsonl(register)):
            raise DrawError("--seeded is in a batch folder; give the file in the pool's own folder")


def _tried(after_dirs, seeded: Path, pool: str, seeded_sha: str, unfinished=None):
    """What each --after folder tried, after checking that none drawn so far is left out. Drawn so far: every
    folder in the register beside the seeded file (if there is one), and that folder itself when it holds the
    first pool's pilot. ``unfinished`` is the folder being drawn again, which the register may already name."""
    given = {Path(d).resolve() for d in after_dirs}
    need = set()
    if (seeded.parent / "papers.jsonl").exists():
        need.add(seeded.parent.resolve())
    registry = seeded.parent / "batches-drawn.jsonl"
    if registry.exists():
        need |= {Path(e["path"]).resolve() for e in _jsonl(registry)}
    if unfinished is not None:
        need.discard(Path(unfinished).resolve())
    if need - given:
        raise DrawError("drawn folders are missing from --after: "
                        + ", ".join(sorted(p.name for p in need - given)))
    out = []
    for d in map(Path, after_dirs):
        d = d.resolve()
        try:
            data = (d / "papers.jsonl").read_bytes()
        except OSError:
            raise DrawError(f"{d.name}: papers.jsonl cannot be read") from None
        if (d / "corpus.json").exists():
            corpus = json.loads((d / "corpus.json").read_text(encoding="utf-8"))
            if corpus.get("papers_sha256", _sha(data)) != _sha(data):
                raise DrawError(f"{d.name}: papers.jsonl differs from its checksum in corpus.json")
            if pool != "pool8" and corpus.get("sample_sha256") != seeded_sha:
                raise DrawError(f"{d.name}: drawn from another sample")
        rows = [json.loads(line) for line in data.decode("utf-8").split("\n") if line.strip()]
        if pool == "pool8":              # the posted list is keyed by DOI
            ids = [normal_doi(r["doi"]) if r.get("doi") else r["paper_id"] for r in rows]
        else:
            ids = [r["paper_id"] for r in rows]
        out.append({"folder": d.name, "ids": ids})
    return out


def _check_part(pool: str, part, seeded: Path) -> None:
    """Pool 5 has parts, each with its own sample; --part must be the one the seeded file is of."""
    if pool != "pool5":
        if part is not None:
            raise DrawError("--part is for pool5 only")
        return
    if not part or not re.fullmatch(r"[a-z0-9]+", part):
        raise DrawError("pool5 needs --part, such as part1")
    found = json.loads((seeded.parent / "harvest.json").read_text(encoding="utf-8")).get("part")
    if found != part:
        raise DrawError(f"the seeded file is of {found}, not {part}")
