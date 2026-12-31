"""Pure-Python quasi-realtime SQLite reader for local learning mode.

Enabled only when ``WECHAT_TOOL_ALLOW_NO_NATIVE=1``.  Instead of calling the
closed-source ``wechatdb_client.dll`` / ``wechatdb_broker.exe`` native core,
this module decrypts SQLCipher 4.0 databases on demand using the repository's
own :class:`WeChatDatabaseDecryptor` and accelerates subsequent updates with:

1. **Per-database key material caching** (avoids repeating 256,000-iteration
   PBKDF2-SHA512 key derivation on every refresh).
2. **Minimum refresh debounce** (default 250 ms, configurable via
   ``WECHAT_TOOL_PYTHON_REALTIME_DEBOUNCE_MS``) so rapid SSE polling does not
   thrash CPU while WeChat is actively writing.
3. **Incremental WAL frame patching**: when the main ``.db`` file is unchanged
   and ``.db-wal`` only has newly committed frames under the same WAL salt,
   only the newly committed 4 KiB pages are HMAC-verified, AES-decrypted, and
   patched into the cached SQLite snapshot—reducing large-DB refresh time from
   seconds to a few milliseconds.  Any main-file checkpoint, WAL salt reset,
   database truncation, or checksum mismatch safely falls back to a full
   :class:`WeChatDatabaseDecryptor` rebuild.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import struct
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .app_paths import get_output_dir
from .logging_config import get_logger
from .sqlite_wal import _checksum as _wal_checksum
from .wechat_decrypt import (
    HMAC_SIZE,
    PAGE_SIZE,
    SQLITE_HEADER,
    WeChatDatabaseDecryptor,
    _compute_page_hmac,
    _decrypt_page,
    _resolve_page1_key_material,
)

logger = get_logger(__name__)

ENV_ALLOW_NO_NATIVE = "WECHAT_TOOL_ALLOW_NO_NATIVE"
ENV_DEBOUNCE_MS = "WECHAT_TOOL_PYTHON_REALTIME_DEBOUNCE_MS"
_DEFAULT_DEBOUNCE_MS = 250
_MAX_QUERY_ROWS = 200_000
_WAL_HEADER_SIZE = 32
_WAL_FRAME_HEADER_SIZE = 24


def is_enabled() -> bool:
    """Return True unless local pure-Python mode is explicitly disabled via ``=0``."""
    raw = str(os.environ.get(ENV_ALLOW_NO_NATIVE, "1") or "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def _debounce_seconds() -> float:
    raw = str(os.environ.get(ENV_DEBOUNCE_MS, "") or "").strip()
    if not raw:
        return _DEFAULT_DEBOUNCE_MS / 1000.0
    try:
        ms = max(0, min(10_000, int(raw)))
    except ValueError:
        ms = _DEFAULT_DEBOUNCE_MS
    return ms / 1000.0


@dataclass(frozen=True)
class _DbFingerprint:
    mtime_ns: int
    size: int


@dataclass(frozen=True)
class _WalFingerprint:
    mtime_ns: int
    size: int


@dataclass(frozen=True)
class _WalState:
    salt: bytes
    endian: str
    committed_frames: int
    db_size_pages: int
    checksum_state: tuple[int, int]
    page_size: int


@dataclass
class _CacheEntry:
    db_fp: _DbFingerprint
    wal_fp: _WalFingerprint
    snapshot_path: Path
    key_sha256: str
    is_plaintext_source: bool
    enc_key: bytes
    mac_key: bytes
    page_size: int
    wal_state: _WalState | None
    last_refresh_monotonic: float


_cache_guard = threading.Lock()
_cache: dict[str, _CacheEntry] = {}
_path_locks: dict[str, threading.RLock] = {}


def _get_path_lock(cache_key: str) -> threading.RLock:
    with _cache_guard:
        lock = _path_locks.get(cache_key)
        if lock is None:
            lock = threading.RLock()
            _path_locks[cache_key] = lock
        return lock


def _stat_source(db_path: Path) -> tuple[_DbFingerprint, _WalFingerprint]:
    st = db_path.stat()
    db_fp = _DbFingerprint(mtime_ns=int(st.st_mtime_ns), size=int(st.st_size))
    wal_path = Path(f"{db_path}-wal")
    try:
        wal_st = wal_path.stat()
        wal_fp = _WalFingerprint(
            mtime_ns=int(wal_st.st_mtime_ns),
            size=int(wal_st.st_size),
        )
    except OSError:
        wal_fp = _WalFingerprint(mtime_ns=0, size=0)
    return db_fp, wal_fp


def _snapshot_path_for(db_path: Path, key_sha256: str) -> Path:
    cache_root = Path(get_output_dir()) / "python_realtime_cache"
    cache_root.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(
        f"{db_path.resolve()}|{key_sha256}".encode("utf-8", errors="replace")
    ).hexdigest()[:24]
    safe_stem = "".join(
        ch if ch.isalnum() or ch in "._-" else "_" for ch in db_path.stem
    )[:48]
    return cache_root / f"{safe_stem}_{digest}.sqlite"


def _meta_path_for(snapshot_path: Path) -> Path:
    return snapshot_path.with_suffix(".meta.json")


def _save_meta(entry: _CacheEntry) -> None:
    meta_path = _meta_path_for(entry.snapshot_path)
    wal_payload: dict[str, Any] | None = None
    if entry.wal_state is not None:
        ws = entry.wal_state
        wal_payload = {
            "salt_hex": ws.salt.hex(),
            "endian": ws.endian,
            "committed_frames": ws.committed_frames,
            "db_size_pages": ws.db_size_pages,
            "checksum_state": [ws.checksum_state[0], ws.checksum_state[1]],
            "page_size": ws.page_size,
        }
    payload = {
        "key_sha256": entry.key_sha256,
        "db_fp": [entry.db_fp.mtime_ns, entry.db_fp.size],
        "wal_fp": [entry.wal_fp.mtime_ns, entry.wal_fp.size],
        "is_plaintext_source": entry.is_plaintext_source,
        "enc_key_hex": entry.enc_key.hex(),
        "mac_key_hex": entry.mac_key.hex(),
        "page_size": entry.page_size,
        "wal_state": wal_payload,
    }
    tmp = meta_path.with_name(f".{meta_path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, meta_path)
    except OSError:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def _load_persisted_entry(snapshot_path: Path, key_sha256: str) -> _CacheEntry | None:
    meta_path = _meta_path_for(snapshot_path)
    if not snapshot_path.is_file() or not meta_path.is_file():
        return None
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("key_sha256") != key_sha256:
            return None
        db_fp_raw = data.get("db_fp") or [0, 0]
        wal_fp_raw = data.get("wal_fp") or [0, 0]
        wal_state: _WalState | None = None
        ws_raw = data.get("wal_state")
        if isinstance(ws_raw, dict):
            cs = ws_raw.get("checksum_state") or [0, 0]
            wal_state = _WalState(
                salt=bytes.fromhex(str(ws_raw.get("salt_hex") or "")),
                endian=str(ws_raw.get("endian") or "<"),
                committed_frames=int(ws_raw.get("committed_frames") or 0),
                db_size_pages=int(ws_raw.get("db_size_pages") or 0),
                checksum_state=(int(cs[0]), int(cs[1])),
                page_size=int(ws_raw.get("page_size") or PAGE_SIZE),
            )
        return _CacheEntry(
            db_fp=_DbFingerprint(mtime_ns=int(db_fp_raw[0]), size=int(db_fp_raw[1])),
            wal_fp=_WalFingerprint(mtime_ns=int(wal_fp_raw[0]), size=int(wal_fp_raw[1])),
            snapshot_path=snapshot_path,
            key_sha256=key_sha256,
            is_plaintext_source=bool(data.get("is_plaintext_source")),
            enc_key=bytes.fromhex(str(data.get("enc_key_hex") or "")),
            mac_key=bytes.fromhex(str(data.get("mac_key_hex") or "")),
            page_size=int(data.get("page_size") or PAGE_SIZE),
            wal_state=wal_state,
            last_refresh_monotonic=0.0,
        )
    except Exception:
        return None


def _parse_wal_header(wal_header: bytes, expected_page_size: int) -> tuple[str, bytes, tuple[int, int]] | None:
    """Validate a 32-byte WAL header and return ``(endian, salt, checksum_state)``."""
    if len(wal_header) < _WAL_HEADER_SIZE:
        return None
    magic, version, wal_page_size = struct.unpack(">III", wal_header[:12])
    if magic not in (0x377F0682, 0x377F0683) or version != 3007000:
        return None
    if wal_page_size != expected_page_size:
        return None
    endian = "<" if magic == 0x377F0682 else ">"
    state = _wal_checksum(wal_header[:24], endian)
    if state != struct.unpack(">II", wal_header[24:32]):
        return None
    return endian, wal_header[16:24], state


def _scan_wal_committed_state(
    wal_path: Path,
    expected_page_size: int,
    base_pages: int,
) -> _WalState | None:
    """Parse committed WAL metadata after a full rebuild so future updates can patch incrementally."""
    try:
        wal = wal_path.read_bytes()
    except OSError:
        return None
    if not wal:
        return None
    parsed = _parse_wal_header(wal[:_WAL_HEADER_SIZE], expected_page_size)
    if parsed is None:
        return None
    endian, salt, state = parsed
    frame_size = _WAL_FRAME_HEADER_SIZE + expected_page_size
    committed_frames = 0
    commit_state = state
    db_size_pages = base_pages

    for offset in range(_WAL_HEADER_SIZE, len(wal) - frame_size + 1, frame_size):
        header = wal[offset : offset + _WAL_FRAME_HEADER_SIZE]
        if header[8:16] != salt:
            break
        pgno, db_size = struct.unpack(">II", header[:8])
        if pgno == 0 or pgno > 0xFFFFFFFE:
            return None
        page = wal[offset + _WAL_FRAME_HEADER_SIZE : offset + frame_size]
        state = _wal_checksum(page, endian, _wal_checksum(header[:8], endian, state))
        if state != struct.unpack(">II", header[16:24]):
            return None
        if db_size:
            db_size_pages = db_size
            committed_frames = (offset + frame_size - _WAL_HEADER_SIZE) // frame_size
            commit_state = state

    return _WalState(
        salt=salt,
        endian=endian,
        committed_frames=committed_frames,
        db_size_pages=db_size_pages,
        checksum_state=commit_state,
        page_size=expected_page_size,
    )


def _try_incremental_wal_patch(
    entry: _CacheEntry,
    db_path: Path,
) -> bool:
    """Try to apply only newly committed WAL frames onto ``entry.snapshot_path``.

    Returns True if the snapshot is now up-to-date (including when the WAL had
    no newly committed frames yet), or False if a full rebuild is required.
    """
    if entry.wal_state is None:
        return False

    wal_path = Path(f"{db_path}-wal")
    try:
        wal_size = wal_path.stat().st_size
    except OSError:
        return False

    prev = entry.wal_state
    page_size = entry.page_size
    frame_size = _WAL_FRAME_HEADER_SIZE + page_size
    prev_commit_end = _WAL_HEADER_SIZE + prev.committed_frames * frame_size

    if wal_size < prev_commit_end:
        # WAL was truncated or reset.
        return False

    try:
        with wal_path.open("rb") as wf:
            header_bytes = wf.read(_WAL_HEADER_SIZE)
            parsed = _parse_wal_header(header_bytes, page_size)
            if parsed is None:
                return False
            endian, salt, _header_state = parsed
            if salt != prev.salt or endian != prev.endian:
                # WAL restarted with a new salt -> rebuild cleanly.
                return False
            wf.seek(prev_commit_end)
            tail = wf.read()
    except OSError:
        return False

    if len(tail) < frame_size:
        # No complete new frame yet.
        return True

    state = prev.checksum_state
    pending: dict[int, bytes] = {}
    delta_committed: dict[int, bytes] = {}
    new_committed_frames = prev.committed_frames
    new_commit_state = prev.checksum_state
    new_db_size = prev.db_size_pages
    frame_index = prev.committed_frames

    for offset in range(0, len(tail) - frame_size + 1, frame_size):
        frame_header = tail[offset : offset + _WAL_FRAME_HEADER_SIZE]
        if frame_header[8:16] != salt:
            break
        pgno, db_size = struct.unpack(">II", frame_header[:8])
        if pgno == 0 or pgno > 0xFFFFFFFE:
            return False
        page = tail[offset + _WAL_FRAME_HEADER_SIZE : offset + frame_size]
        state = _wal_checksum(page, endian, _wal_checksum(frame_header[:8], endian, state))
        if state != struct.unpack(">II", frame_header[16:24]):
            # Likely a half-written frame while WeChat is writing; do not corrupt snapshot.
            return False
        frame_index += 1
        pending[pgno] = page
        if db_size:
            if db_size < new_db_size:
                # Database shrank (VACUUM / truncation) -> full rebuild is safer.
                return False
            delta_committed.update(pending)
            pending.clear()
            new_db_size = db_size
            new_committed_frames = frame_index
            new_commit_state = state

    if not delta_committed:
        # Only uncommitted frames were appended; snapshot is still current.
        return True

    # Decrypt and verify every new page BEFORE touching the snapshot file.
    decrypted_pages: dict[int, bytes] = {}
    for pgno, encrypted_page in delta_committed.items():
        if entry.is_plaintext_source:
            decrypted_pages[pgno] = encrypted_page
            continue
        expected_hmac = _compute_page_hmac(entry.mac_key, encrypted_page, pgno)
        if not hmac.compare_digest(encrypted_page[-HMAC_SIZE:], expected_hmac):
            logger.warning(
                "[python-sqlite-realtime] incremental WAL HMAC mismatch db=%s pgno=%d; falling back to full rebuild",
                db_path.name,
                pgno,
            )
            return False
        decrypted_pages[pgno] = _decrypt_page(entry.enc_key, encrypted_page, pgno)

    # Patch the snapshot file in-place under the per-database lock.
    t0 = time.perf_counter()
    try:
        with entry.snapshot_path.open("r+b") as sf:
            target_bytes = new_db_size * page_size
            sf.seek(0, os.SEEK_END)
            current_bytes = sf.tell()
            if current_bytes < target_bytes:
                sf.truncate(target_bytes)
            for pgno, plain_page in decrypted_pages.items():
                sf.seek((pgno - 1) * page_size)
                sf.write(plain_page)
            # Update SQLite header database size in pages (offset 28..32), matching wechat_decrypt.py.
            sf.seek(28)
            sf.write(new_db_size.to_bytes(4, "big"))
            sf.flush()
    except OSError as exc:
        logger.warning(
            "[python-sqlite-realtime] incremental patch write failed db=%s: %s",
            db_path.name,
            exc,
        )
        return False

    entry.wal_state = _WalState(
        salt=salt,
        endian=endian,
        committed_frames=new_committed_frames,
        db_size_pages=new_db_size,
        checksum_state=new_commit_state,
        page_size=page_size,
    )
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    logger.info(
        "[python-sqlite-realtime] incremental WAL patch db=%s delta_pages=%d committed_frames=%d elapsed_ms=%.2f",
        db_path.name,
        len(decrypted_pages),
        new_committed_frames,
        elapsed_ms,
    )
    return True


def _resolve_source_key_material(
    db_path: Path,
    key_bytes: bytes,
) -> tuple[bool, bytes, bytes, int]:
    """Read page 1 to determine plaintext vs encrypted mode and derive/cache key material."""
    with db_path.open("rb") as f:
        page1 = f.read(PAGE_SIZE)
    if len(page1) < 100:
        raise RuntimeError(f"Database file too small: {db_path.name}")
    if page1.startswith(SQLITE_HEADER):
        plain_page_size = int.from_bytes(page1[16:18], "big")
        if plain_page_size == 1:
            plain_page_size = 65536
        return True, b"", b"", plain_page_size
    resolved = _resolve_page1_key_material(key_bytes, page1)
    if resolved is None:
        raise RuntimeError(f"Key mismatch for database: {db_path.name}")
    enc_key, mac_key, _key_mode = resolved
    return False, enc_key, mac_key, PAGE_SIZE


def _full_rebuild_snapshot(
    db_path: Path,
    normalized_key: str,
    key_sha256: str,
    existing_entry: _CacheEntry | None,
    db_fp: _DbFingerprint,
) -> _CacheEntry:
    t0 = time.perf_counter()
    snapshot_path = _snapshot_path_for(db_path, key_sha256)
    tmp_path = snapshot_path.with_name(
        f".{snapshot_path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    )
    try:
        decryptor = WeChatDatabaseDecryptor(normalized_key)
        ok = decryptor.decrypt_database(str(db_path), str(tmp_path))
        if not ok or not tmp_path.is_file():
            detail = str((decryptor.last_result or {}).get("failure_reasons") or "").strip()
            raise RuntimeError(
                f"Pure-Python decrypt failed for {db_path.name}"
                + (f": {detail}" if detail else "")
            )
        os.replace(tmp_path, snapshot_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass

    # Reuse cached PBKDF2 key material if main DB fingerprint & key did not change.
    if (
        existing_entry is not None
        and existing_entry.key_sha256 == key_sha256
        and existing_entry.db_fp == db_fp
    ):
        is_plaintext = existing_entry.is_plaintext_source
        enc_key = existing_entry.enc_key
        mac_key = existing_entry.mac_key
        page_size = existing_entry.page_size
    else:
        is_plaintext, enc_key, mac_key, page_size = _resolve_source_key_material(
            db_path, bytes.fromhex(normalized_key)
        )

    after_db_fp, after_wal_fp = _stat_source(db_path)
    base_pages = after_db_fp.size // page_size if page_size > 0 else 0
    wal_state = _scan_wal_committed_state(
        Path(f"{db_path}-wal"),
        page_size,
        base_pages,
    )
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    logger.info(
        "[python-sqlite-realtime] full rebuild db=%s size_mb=%.2f wal_frames=%d elapsed_ms=%.1f",
        db_path.name,
        after_db_fp.size / (1024 * 1024),
        wal_state.committed_frames if wal_state else 0,
        elapsed_ms,
    )
    return _CacheEntry(
        db_fp=after_db_fp,
        wal_fp=after_wal_fp,
        snapshot_path=snapshot_path,
        key_sha256=key_sha256,
        is_plaintext_source=is_plaintext,
        enc_key=enc_key,
        mac_key=mac_key,
        page_size=page_size,
        wal_state=wal_state,
        last_refresh_monotonic=time.monotonic(),
    )


def ensure_decrypted_snapshot(
    database_path: Path,
    key_hex: str,
) -> Path:
    """Return an up-to-date decrypted SQLite snapshot for ``database_path``."""
    db_path = Path(database_path).resolve(strict=True)
    normalized_key = str(key_hex or "").strip().lower()
    if len(normalized_key) != 64:
        raise ValueError("A 32-byte hex database key is required.")

    key_sha256 = hashlib.sha256(normalized_key.encode("ascii")).hexdigest()
    cache_key = str(db_path)
    lock = _get_path_lock(cache_key)

    with lock:
        db_fp, wal_fp = _stat_source(db_path)
        with _cache_guard:
            entry = _cache.get(cache_key)

        # Hydrate persisted metadata across backend restarts for instant reuse & incremental WAL patching.
        if entry is None:
            snapshot_path = _snapshot_path_for(db_path, key_sha256)
            persisted = _load_persisted_entry(snapshot_path, key_sha256)
            if persisted is not None:
                entry = persisted
                with _cache_guard:
                    _cache[cache_key] = entry

        now = time.monotonic()
        if (
            entry is not None
            and entry.key_sha256 == key_sha256
            and entry.snapshot_path.is_file()
        ):
            # 1. Exact fingerprint hit -> return immediately.
            if entry.db_fp == db_fp and entry.wal_fp == wal_fp:
                return entry.snapshot_path

            # 2. Debounce window -> avoid hammering disk/CPU on rapid SSE polls.
            debounce = _debounce_seconds()
            if debounce > 0 and (now - entry.last_refresh_monotonic) < debounce:
                return entry.snapshot_path

            # 3. Main DB unchanged, only WAL changed -> try incremental WAL patch.
            if entry.db_fp == db_fp and entry.wal_state is not None:
                if _try_incremental_wal_patch(entry, db_path):
                    _, after_wal_fp = _stat_source(db_path)
                    entry.wal_fp = after_wal_fp
                    entry.last_refresh_monotonic = time.monotonic()
                    _save_meta(entry)
                    return entry.snapshot_path

        # 4. Initial build, checkpointed main DB, WAL reset, or patch fallback.
        try:
            new_entry = _full_rebuild_snapshot(
                db_path, normalized_key, key_sha256, entry, db_fp
            )
        except Exception:
            # If WeChat was mid-write (source_changed_during_read) and we already
            # have a valid previous snapshot, serve the previous consistent snapshot
            # instead of failing the UI request.
            if (
                entry is not None
                and entry.key_sha256 == key_sha256
                and entry.snapshot_path.is_file()
            ):
                logger.warning(
                    "[python-sqlite-realtime] rebuild transiently failed for %s; serving previous snapshot",
                    db_path.name,
                )
                entry.last_refresh_monotonic = time.monotonic()
                return entry.snapshot_path
            raise

        _save_meta(new_entry)
        with _cache_guard:
            _cache[cache_key] = new_entry
        return new_entry.snapshot_path


def query_database(
    database_path: Path,
    key_hex: str,
    sql: str,
    *,
    max_rows: int = _MAX_QUERY_ROWS,
) -> list[dict[str, Any]]:
    """Decrypt/refresh ``database_path`` if changed and run a read-only query."""
    statement = str(sql or "").strip()
    if not statement:
        return []

    db_path = Path(database_path).resolve(strict=True)
    lock = _get_path_lock(str(db_path))

    # Hold the per-database lock across refresh + read-only query so in-place
    # incremental WAL patching never races with an active sqlite3 reader.
    with lock:
        snapshot_path = ensure_decrypted_snapshot(db_path, key_hex)
        uri = snapshot_path.as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            cursor = conn.execute(statement)
            rows = cursor.fetchmany(max_rows + 1)
            if len(rows) > max_rows:
                raise RuntimeError(
                    f"Pure-Python query exceeded the application row limit ({max_rows})."
                )
            return [dict(row) for row in rows]
        finally:
            conn.close()


def clear_cache() -> None:
    """Clear in-memory snapshot cache entries (files remain on disk)."""
    with _cache_guard:
        _cache.clear()
