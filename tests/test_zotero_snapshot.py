from contextlib import closing
from datetime import timedelta
import hashlib
import json
import sqlite3
import stat

import pytest

from src import zotero_snapshot


@pytest.fixture
def zotero_source(tmp_path):
    source = tmp_path / "zotero.sqlite"
    with closing(sqlite3.connect(source)) as db:
        db.executescript("""
            CREATE TABLE itemTypes (itemTypeID, typeName);
            CREATE TABLE items (itemID, itemTypeID, libraryID, key);
            CREATE TABLE deletedItems (itemID);
            CREATE TABLE itemData (itemID, fieldID, valueID);
            CREATE TABLE fields (fieldID, fieldName);
            CREATE TABLE itemDataValues (valueID, value);
            CREATE TABLE creators (creatorID, firstName, lastName, fieldMode);
            CREATE TABLE creatorTypes (creatorTypeID, creatorType);
            CREATE TABLE itemCreators (itemID, creatorID, creatorTypeID, orderIndex);
            INSERT INTO itemTypes VALUES (1, 'journalArticle'), (2, 'attachment'), (3, 'note');
            INSERT INTO items VALUES (1, 1, 1, 'ARTICLE1'), (2, 2, 1, 'ATTACH01'),
                (3, 1, 1, 'DELETED1'), (4, 3, 1, 'NOTE0001');
            INSERT INTO deletedItems VALUES (3);
            INSERT INTO fields VALUES (1, 'title'), (2, 'date');
            INSERT INTO itemDataValues VALUES (1, 'A {paper} & result'), (2, '2025-06-04'),
                (3, 'Excluded attachment'), (4, 'Excluded note');
            INSERT INTO itemData VALUES (1, 1, 1), (1, 2, 2), (2, 1, 3), (4, 1, 4);
            INSERT INTO creators VALUES (1, 'Jane', 'Example', 0);
            INSERT INTO creatorTypes VALUES (1, 'author');
            INSERT INTO itemCreators VALUES (1, 1, 1, 0);
        """)
    storage = tmp_path / "storage" / "ATTACH01"
    storage.mkdir(parents=True)
    (storage / "article.pdf").write_bytes(b"fixture attachment")
    return source


def test_publish_metadata_and_open_verified_read_only_snapshot(zotero_source, tmp_path):
    original = zotero_source.read_bytes()
    snapshot = zotero_snapshot.build_snapshot(zotero_source, tmp_path / "snapshots?#")
    assert zotero_source.read_bytes() == original
    files = {path.name: path for path in snapshot.directory.iterdir()}
    assert set(files) == {"manifest.json", "zotero.sqlite", "library.json", "library.bib"}
    assert all(stat.S_IMODE(file.stat().st_mode) == 0o400 for file in files.values())
    assert stat.S_IMODE(snapshot.directory.stat().st_mode) == 0o500
    manifest = json.loads(files["manifest.json"].read_text())
    digest = hashlib.sha256(files["zotero.sqlite"].read_bytes()).hexdigest()
    assert manifest == {"sha256": digest, "created_at": snapshot.created_at.isoformat(),
                        "item_count": 1, "source": str(zotero_source),
                        "exports_sha256": {name: hashlib.sha256(files[name].read_bytes()).hexdigest()
                                           for name in ("library.json", "library.bib")}}
    [paper] = json.loads(files["library.json"].read_text())
    assert paper["key"] == "ARTICLE1" and paper["fields"]["date"] == "2025-06-04"
    assert files["library.bib"].read_text() == (
        "@article{zotero-1-ARTICLE1,\n"
        "  title = {A \\textbraceleft{}paper\\textbraceright{} \\& result},\n"
        "  year = {2025},\n"
        "  author = {Example, Jane},\n"
        "}\n"
    )

    current = zotero_snapshot.current_snapshot(snapshot.directory.parent)
    assert current == snapshot
    assert current.provenance() == {"sha256": digest, "created_at": manifest["created_at"]}
    with closing(current.open()) as db:
        assert db.execute("SELECT count(*) FROM items").fetchone() == (4,)
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            db.execute("DELETE FROM items")


@pytest.mark.parametrize("modified", ["zotero.sqlite", "library.json"])
def test_refuse_stale_missing_and_tampered_snapshots(zotero_source, tmp_path, monkeypatch, modified):
    root = tmp_path / "snapshots"
    with pytest.raises(zotero_snapshot.SnapshotUnavailable, match="zotero_snapshot_missing"):
        zotero_snapshot.current_snapshot(root)
    monkeypatch.setenv("ODYSSEUS_ZOTERO_SNAPSHOT_MAX_AGE_HOURS", "1")
    snapshot = zotero_snapshot.build_snapshot(zotero_source, root)
    with pytest.raises(zotero_snapshot.SnapshotUnavailable, match="zotero_snapshot_stale"):
        zotero_snapshot.current_snapshot(root, now=snapshot.created_at + timedelta(hours=1))
    db = snapshot.directory / modified
    db.chmod(0o600)
    db.write_bytes(b"tampered")
    with pytest.raises(zotero_snapshot.SnapshotUnavailable, match="zotero_snapshot_invalid"):
        zotero_snapshot.current_snapshot(root)


def test_locked_source_does_not_publish(zotero_source, tmp_path):
    root = tmp_path / "snapshots"
    prior = zotero_snapshot.build_snapshot(zotero_source, root)
    with closing(sqlite3.connect(zotero_source)) as db:
        db.execute("BEGIN EXCLUSIVE")
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            zotero_snapshot.build_snapshot(zotero_source, root)
    assert list(root.iterdir()) == [prior.directory]
    assert zotero_snapshot.current_snapshot(root) == prior


@pytest.mark.asyncio
async def test_scheduler_refreshes_only_when_configured_and_due(zotero_source, tmp_path, monkeypatch):
    import asyncio

    from src.task_scheduler import TaskScheduler

    async def run_requested_backup(func, *args):
        return func(*args)

    monkeypatch.setattr(asyncio, "to_thread", run_requested_backup)
    root = tmp_path / "snapshots"
    monkeypatch.setenv("ODYSSEUS_ZOTERO_SNAPSHOT_DIR", str(root))
    monkeypatch.delenv("ODYSSEUS_ZOTERO_SOURCE_DB", raising=False)
    scheduler = TaskScheduler(session_manager=None)
    scheduler._run_zotero_snapshot_if_due()
    assert scheduler._zotero_snapshot_task is None

    monkeypatch.setenv("ODYSSEUS_ZOTERO_SOURCE_DB", str(zotero_source))
    scheduler._run_zotero_snapshot_if_due()
    initial = scheduler._zotero_snapshot_task
    scheduler._run_zotero_snapshot_if_due()
    assert scheduler._zotero_snapshot_task is initial
    assert await initial == zotero_snapshot.current_snapshot(root)
    scheduler._run_zotero_snapshot_if_due()
    assert scheduler._zotero_snapshot_task is initial


def test_prune_removes_old_snapshots_only(zotero_source, tmp_path):
    root = tmp_path / "snapshots"
    root.mkdir()
    stale = root / ("20200101T000000000000Z-" + "0" * 32)
    stale.mkdir()
    (stale / "library.json").write_bytes(b"stale")
    (stale / "library.json").chmod(0o400)
    stale.chmod(0o500)
    (root / "unrelated").mkdir()
    first = zotero_snapshot.build_snapshot(zotero_source, root).directory
    second = zotero_snapshot.build_snapshot(zotero_source, root).directory
    assert not stale.exists()
    assert (root / "unrelated").exists()
    assert {p.name for p in root.iterdir()} == {first.name, second.name, "unrelated"}
