"""Publish and read local Zotero snapshots without accessing attachments."""

from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
from tempfile import mkdtemp
from uuid import uuid4

from src.constants import DATA_DIR

DATABASE = "zotero.sqlite"
EXPORTS = ("library.json", "library.bib")
DEFAULT_MAX_AGE_HOURS = 48
REFRESH_INTERVAL_SECONDS = 24 * 60 * 60
_SNAPSHOT_NAME = re.compile(r"\d{8}T\d{12}Z-[a-f0-9]{32}")
RETAIN_DAYS = 7


class SnapshotUnavailable(ValueError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def snapshot_root() -> Path:
    return Path(os.getenv("ODYSSEUS_ZOTERO_SNAPSHOT_DIR") or Path(DATA_DIR) / "zotero" / "snapshots")


def _location(db: Path, *, immutable: bool = False) -> str:
    return db.absolute().as_uri() + "?mode=ro" + ("&immutable=1" if immutable else "")


def _sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


@dataclass(frozen=True)
class Snapshot:
    directory: Path
    sha256: str
    created_at: datetime

    def provenance(self) -> dict[str, str]:
        return {"sha256": self.sha256, "created_at": self.created_at.isoformat()}

    def open(self) -> sqlite3.Connection:
        """Open this pinned database. Callers own the connection."""
        return sqlite3.connect(_location(self.directory / DATABASE, immutable=True), uri=True)


def current_snapshot(root: Path | None = None, *, now: datetime | None = None) -> Snapshot:
    """Resolve a complete, fresh snapshot and verify its file digests."""
    root = root if root is not None else snapshot_root()
    now = now if now is not None else datetime.now(timezone.utc)
    try:
        age = timedelta(hours=float(os.getenv("ODYSSEUS_ZOTERO_SNAPSHOT_MAX_AGE_HOURS",
                                               DEFAULT_MAX_AGE_HOURS)))
    except (ValueError, OverflowError) as exc:
        raise SnapshotUnavailable("zotero_snapshot_invalid") from exc
    if age <= timedelta(0):
        raise SnapshotUnavailable("zotero_snapshot_invalid")
    try:
        directory = max((p for p in root.iterdir() if _SNAPSHOT_NAME.fullmatch(p.name)), default=None)
    except FileNotFoundError:
        directory = None
    except OSError as exc:
        raise SnapshotUnavailable("zotero_snapshot_invalid") from exc
    if directory is None:
        raise SnapshotUnavailable("zotero_snapshot_missing")
    try:
        files = [directory / name for name in (DATABASE, "manifest.json", *EXPORTS)]
        if directory.is_symlink() or any(p.is_symlink() or not p.is_file() for p in files):
            raise ValueError("incomplete snapshot")
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        created_at = datetime.fromisoformat(manifest["created_at"])
        sha256 = manifest["sha256"]
        if (created_at.utcoffset() != timedelta(0) or now < created_at
                or not re.fullmatch(r"[a-f0-9]{64}", sha256)
                or not directory.name.startswith(created_at.strftime("%Y%m%dT%H%M%S%fZ-"))):
            raise ValueError("invalid snapshot manifest")
        if now - created_at >= age:
            raise SnapshotUnavailable("zotero_snapshot_stale")
        if _sha256(directory / DATABASE) != sha256:
            raise ValueError("snapshot digest mismatch")
        if any(_sha256(directory / name) != manifest["exports_sha256"][name] for name in EXPORTS):
            raise ValueError("snapshot export digest mismatch")
    except SnapshotUnavailable:
        raise
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise SnapshotUnavailable("zotero_snapshot_invalid") from exc
    return Snapshot(directory.absolute(), sha256, created_at)


def _metadata(db: sqlite3.Connection) -> list[dict]:
    items = {
        item_id: {"library_id": library, "key": key, "type": item_type, "fields": {}, "creators": []}
        for item_id, library, key, item_type in db.execute("""
            SELECT i.itemID, i.libraryID, i.key, t.typeName
            FROM items i JOIN itemTypes t USING (itemTypeID)
            WHERE t.typeName NOT IN ('attachment', 'note', 'annotation')
              AND NOT EXISTS (SELECT 1 FROM deletedItems d WHERE d.itemID = i.itemID)
            ORDER BY i.libraryID, i.key
        """)
    }
    for item_id, field, value in db.execute("""
        SELECT d.itemID, f.fieldName, v.value FROM itemData d
        JOIN fields f USING (fieldID) JOIN itemDataValues v USING (valueID)
        ORDER BY d.itemID, f.fieldName
    """):
        if item_id in items:
            items[item_id]["fields"][field] = value
    for item_id, role, first, last, mode in db.execute("""
        SELECT ic.itemID, t.creatorType, c.firstName, c.lastName, c.fieldMode
        FROM itemCreators ic JOIN creators c USING (creatorID)
        JOIN creatorTypes t USING (creatorTypeID)
        ORDER BY ic.itemID, ic.orderIndex
    """):
        if item_id in items:
            items[item_id]["creators"].append({
                "role": role, "first_name": first, "last_name": last, "field_mode": mode,
            })
    return list(items.values())


_BIB_TYPES = {"journalArticle": "article", "book": "book", "bookSection": "incollection",
              "conferencePaper": "inproceedings", "thesis": "phdthesis", "report": "techreport"}
_BIB_FIELDS = {"title": "title", "publicationTitle": "journal", "bookTitle": "booktitle",
               "proceedingsTitle": "booktitle", "publisher": "publisher", "volume": "volume",
               "issue": "number", "pages": "pages", "DOI": "doi", "url": "url", "ISBN": "isbn"}
_BIB_ESCAPE = str.maketrans({"\\": r"\textbackslash{}", "{": r"\textbraceleft{}", "}": r"\textbraceright{}", "%": r"\%",
                            "&": r"\&", "#": r"\#", "_": r"\_", "$": r"\$",
                            "^": r"\textasciicircum{}", "~": r"\textasciitilde{}"})


def _bib_value(value: str) -> str:
    return " ".join(value.split()).translate(_BIB_ESCAPE)


def _bib_entry(item: dict) -> str:
    fields = {target: _bib_value(item["fields"][source])
              for source, target in _BIB_FIELDS.items() if item["fields"].get(source)}
    year = re.match(r"\d{4}", item["fields"].get("date") or "")
    if year:
        fields["year"] = year[0]
    for role in ("author", "editor"):
        names = []
        for creator in item["creators"]:
            if creator["role"] == role:
                last = _bib_value(creator["last_name"] or "")
                first = _bib_value(creator["first_name"] or "")
                names.append("{" + last + "}" if creator["field_mode"] else ", ".join(filter(None, (last, first))))
        if names:
            fields[role] = " and ".join(names)
    key = f"zotero-{item['library_id']}-{item['key']}"
    entry_type = _BIB_TYPES.get(item["type"], "misc")
    lines = [f"@{entry_type}{{{key},", *(f"  {k} = {{{v}}}," for k, v in fields.items()), "}"]
    return "\n".join(lines)


def _prune(root: Path, keep: str, now: datetime) -> None:
    """Remove snapshot directories older than RETAIN_DAYS; never touch the just-published one."""
    for path in root.iterdir():
        if path.name == keep or path.is_symlink() or not _SNAPSHOT_NAME.fullmatch(path.name):
            continue
        created = datetime.strptime(path.name[:22], "%Y%m%dT%H%M%S%fZ").replace(tzinfo=timezone.utc)
        if now - created >= timedelta(days=RETAIN_DAYS):
            try:
                path.chmod(0o700)
                shutil.rmtree(path)
            except OSError:
                continue


def _check_backup(status: int, remaining: int, total: int) -> None:
    if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        raise sqlite3.OperationalError("Zotero database is locked")


def build_snapshot(source: Path, root: Path | None = None) -> Snapshot:
    """Backup the configured database, then publish its bundle with one rename."""
    source = source.resolve(strict=True)
    root = root if root is not None else snapshot_root()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    directory = Path(mkdtemp(dir=root, prefix=".build-"))
    try:
        db_path = directory / DATABASE
        with closing(sqlite3.connect(_location(source), uri=True, timeout=0)) as original:
            with closing(sqlite3.connect(db_path)) as backup:
                original.backup(backup, pages=256, progress=_check_backup)
                backup.execute("PRAGMA journal_mode=DELETE")
                items = _metadata(backup)
        created_at = datetime.now(timezone.utc)
        snapshot = Snapshot(root.absolute() / (created_at.strftime("%Y%m%dT%H%M%S%fZ-") + uuid4().hex),
                            _sha256(db_path), created_at)
        (directory / "library.json").write_text(json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (directory / "library.bib").write_text("\n\n".join(map(_bib_entry, items)) + "\n", encoding="utf-8")
        manifest = {**snapshot.provenance(), "source": str(source), "item_count": len(items),
                    "exports_sha256": {name: _sha256(directory / name) for name in EXPORTS}}
        (directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        for path in directory.iterdir():
            path.chmod(0o400)
        directory.chmod(0o500)
        directory.rename(snapshot.directory)
    finally:
        if directory.exists():
            directory.chmod(0o700)
            shutil.rmtree(directory)
    try:
        _prune(root, snapshot.directory.name, snapshot.created_at)
    except OSError:
        pass
    return snapshot


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--root", type=Path)
    args = parser.parse_args()
    print(build_snapshot(args.source, args.root).directory)
