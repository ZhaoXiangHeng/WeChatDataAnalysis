from __future__ import annotations

import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

from wechat_decrypt_tool import python_sqlite_realtime as psr


def _create_wal_sqlite(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA page_size = 4096")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA wal_autocheckpoint = 0")
    conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, body TEXT)")
    conn.execute("INSERT INTO items (id, body) VALUES (1, 'hello')")
    conn.commit()
    return conn


def test_incremental_wal_patch_avoids_full_rebuild(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WECHAT_TOOL_ALLOW_NO_NATIVE", "1")
    monkeypatch.setenv("WECHAT_TOOL_PYTHON_REALTIME_DEBOUNCE_MS", "0")
    monkeypatch.setattr(psr, "get_output_dir", lambda: tmp_path / "out")
    psr.clear_cache()

    db_path = tmp_path / "sample.db"
    key_hex = "00" * 32
    conn = _create_wal_sqlite(db_path)
    try:
        rows1 = psr.query_database(db_path, key_hex, "SELECT id, body FROM items ORDER BY id")
        assert rows1 == [{"id": 1, "body": "hello"}]

        # Append a new WAL-only transaction (autocheckpoint=0 keeps main .db unchanged).
        conn.execute("INSERT INTO items (id, body) VALUES (2, 'world')")
        conn.commit()

        with patch.object(psr, "_full_rebuild_snapshot", wraps=psr._full_rebuild_snapshot) as spy_rebuild:
            rows2 = psr.query_database(db_path, key_hex, "SELECT id, body FROM items ORDER BY id")
            assert rows2 == [
                {"id": 1, "body": "hello"},
                {"id": 2, "body": "world"},
            ]
            # Must have taken the incremental WAL patch path, not full rebuild.
            assert spy_rebuild.call_count == 0

        integrity = psr.query_database(db_path, key_hex, "PRAGMA integrity_check")
        assert integrity == [{"integrity_check": "ok"}]

        # Force a checkpoint + WAL reset; reader must safely fall back to full rebuild.
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute("INSERT INTO items (id, body) VALUES (3, 'after-checkpoint')")
        conn.commit()

        rows3 = psr.query_database(db_path, key_hex, "SELECT id, body FROM items ORDER BY id")
        assert rows3 == [
            {"id": 1, "body": "hello"},
            {"id": 2, "body": "world"},
            {"id": 3, "body": "after-checkpoint"},
        ]
    finally:
        conn.close()
        psr.clear_cache()


def test_debounce_window_skips_immediate_refresh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WECHAT_TOOL_ALLOW_NO_NATIVE", "1")
    monkeypatch.setenv("WECHAT_TOOL_PYTHON_REALTIME_DEBOUNCE_MS", "5000")
    monkeypatch.setattr(psr, "get_output_dir", lambda: tmp_path / "out")
    psr.clear_cache()

    db_path = tmp_path / "debounce.db"
    key_hex = "11" * 32
    conn = _create_wal_sqlite(db_path)
    try:
        rows1 = psr.query_database(db_path, key_hex, "SELECT id, body FROM items ORDER BY id")
        assert len(rows1) == 1

        conn.execute("INSERT INTO items (id, body) VALUES (2, 'debounced')")
        conn.commit()

        # Inside the 5000 ms debounce window, cached snapshot is served immediately.
        rows_cached = psr.query_database(db_path, key_hex, "SELECT id, body FROM items ORDER BY id")
        assert len(rows_cached) == 1

        # Once debounce is set to 0, incremental patch picks up the new row.
        monkeypatch.setenv("WECHAT_TOOL_PYTHON_REALTIME_DEBOUNCE_MS", "0")
        rows_fresh = psr.query_database(db_path, key_hex, "SELECT id, body FROM items ORDER BY id")
        assert len(rows_fresh) == 2
    finally:
        conn.close()
        psr.clear_cache()


def test_persisted_meta_supports_cross_restart_incremental_wal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WECHAT_TOOL_ALLOW_NO_NATIVE", "1")
    monkeypatch.setenv("WECHAT_TOOL_PYTHON_REALTIME_DEBOUNCE_MS", "0")
    monkeypatch.setattr(psr, "get_output_dir", lambda: tmp_path / "out")
    psr.clear_cache()

    db_path = tmp_path / "restart.db"
    key_hex = "22" * 32
    conn = _create_wal_sqlite(db_path)
    try:
        assert len(psr.query_database(db_path, key_hex, "SELECT * FROM items")) == 1

        # Simulate backend restart by wiping in-memory cache.
        psr.clear_cache()

        conn.execute("INSERT INTO items (id, body) VALUES (2, 'across-restart')")
        conn.commit()

        with patch.object(psr, "_full_rebuild_snapshot", wraps=psr._full_rebuild_snapshot) as spy_rebuild:
            rows = psr.query_database(db_path, key_hex, "SELECT id, body FROM items ORDER BY id")
            assert rows == [
                {"id": 1, "body": "hello"},
                {"id": 2, "body": "across-restart"},
            ]
            # Must hydrate from .meta.json and patch incrementally without full rebuild.
            assert spy_rebuild.call_count == 0
    finally:
        conn.close()
        psr.clear_cache()
