"""Self-contained SQLCipher 4.0 + incremental WAL reader for standalone CLI mode.

Supports both:
- Plaintext SQLite databases (reads directly, merging WAL if present)
- WeChat 4.x SQLCipher 4.0 encrypted databases (PBKDF2-SHA512 256,000 rounds,
  HMAC-SHA512, AES-256-CBC, 4096-byte pages, 80-byte reserve: 16 IV + 64 HMAC)

Decrypted snapshots and WAL metadata are cached on disk so repeated CLI
invocations only decrypt newly committed WAL frames instead of the full file.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import struct
import uuid
from pathlib import Path
from typing import Any

from .config import cache_dir

SQLITE_HEADER = b"SQLite format 3\x00"
PAGE_SIZE = 4096
SALT_SIZE = 16
IV_SIZE = 16
HMAC_SIZE = 64
RESERVE_SIZE = 80
KDF_ITERATIONS = 256_000
WAL_HEADER_SIZE = 32
WAL_FRAME_HEADER_SIZE = 24


def _import_aes():
    try:
        from Crypto.Cipher import AES
        return AES
    except ImportError as exc:
        raise RuntimeError(
            "本地直连解密模式需要 pycryptodome。请先安装：`pip install pycryptodome` "
            "（或启动 WeChatDataAnalysis 桌面版以自动走 API 模式）。"
        ) from exc


def _wal_checksum(data: bytes, endian: str, state: tuple[int, int] = (0, 0)) -> tuple[int, int]:
    a, b = state
    for x, y in struct.iter_unpack(endian + "II", data):
        a = (a + x + b) & 0xFFFFFFFF
        b = (b + y + a) & 0xFFFFFFFF
    return a, b


def _derive_mac_key(enc_key: bytes, salt: bytes) -> bytes:
    mac_salt = bytes(b ^ 0x3A for b in salt)
    return hashlib.pbkdf2_hmac("sha512", enc_key, mac_salt, 2, dklen=32)


def _compute_page_hmac(mac_key: bytes, page: bytes, page_num: int) -> bytes:
    offset = SALT_SIZE if page_num == 1 else 0
    data_end = PAGE_SIZE - RESERVE_SIZE + IV_SIZE
    mac = hmac.new(mac_key, digestmod=hashlib.sha512)
    mac.update(page[offset:data_end])
    mac.update(struct.pack("<I", page_num))
    return mac.digest()


def _resolve_keys_for_page1(key_bytes: bytes, page1: bytes) -> tuple[bytes, bytes]:
    if len(page1) < PAGE_SIZE:
        raise RuntimeError("数据库文件小于 4096 字节，无法解密。")
    salt = page1[:SALT_SIZE]
    stored_hmac = page1[PAGE_SIZE - HMAC_SIZE : PAGE_SIZE]

    # Mode 1: raw 32-byte encryption key directly.
    raw_mac = _derive_mac_key(key_bytes, salt)
    if hmac.compare_digest(stored_hmac, _compute_page_hmac(raw_mac, page1, 1)):
        return key_bytes, raw_mac

    # Mode 2: SQLCipher 4.0 passphrase derivation (256,000 PBKDF2-SHA512).
    enc_key = hashlib.pbkdf2_hmac("sha512", key_bytes, salt, KDF_ITERATIONS, dklen=32)
    mac_key = _derive_mac_key(enc_key, salt)
    if hmac.compare_digest(stored_hmac, _compute_page_hmac(mac_key, page1, 1)):
        return enc_key, mac_key

    raise RuntimeError("Page 1 HMAC 校验失败：数据库密钥与该数据库不匹配。")


def _decrypt_page(enc_key: bytes, page: bytes, page_num: int) -> bytes:
    AES = _import_aes()
    iv = page[PAGE_SIZE - RESERVE_SIZE : PAGE_SIZE - RESERVE_SIZE + IV_SIZE]
    offset = SALT_SIZE if page_num == 1 else 0
    ciphertext = page[offset : PAGE_SIZE - RESERVE_SIZE]
    plain = AES.new(enc_key, AES.MODE_CBC, iv).decrypt(ciphertext)
    if page_num == 1:
        return SQLITE_HEADER + plain + (b"\x00" * RESERVE_SIZE)
    return plain + (b"\x00" * RESERVE_SIZE)


def _parse_wal_header(header: bytes, expected_page_size: int) -> tuple[str, bytes, tuple[int, int]] | None:
    if len(header) < WAL_HEADER_SIZE:
        return None
    magic, version, wal_page_size = struct.unpack(">III", header[:12])
    if magic not in (0x377F0682, 0x377F0683) or version != 3007000:
        return None
    if wal_page_size != expected_page_size:
        return None
    endian = "<" if magic == 0x377F0682 else ">"
    state = _wal_checksum(header[:24], endian)
    if state != struct.unpack(">II", header[24:32]):
        return None
    return endian, header[16:24], state


def _collect_wal_committed(
    wal: bytes,
    page_size: int,
    base_pages: int,
) -> tuple[dict[int, bytes], dict[str, Any]]:
    meta: dict[str, Any] = {
        "salt_hex": "",
        "endian": "",
        "committed_frames": 0,
        "db_size_pages": base_pages,
        "checksum_state": [0, 0],
    }
    if not wal:
        return {}, meta
    parsed = _parse_wal_header(wal[:WAL_HEADER_SIZE], page_size)
    if parsed is None:
        return {}, meta
    endian, salt, state = parsed
    frame_size = WAL_FRAME_HEADER_SIZE + page_size
    pending: dict[int, bytes] = {}
    committed: dict[int, bytes] = {}
    size = base_pages
    committed_frames = 0
    commit_state = state

    for offset in range(WAL_HEADER_SIZE, len(wal) - frame_size + 1, frame_size):
        header = wal[offset : offset + WAL_FRAME_HEADER_SIZE]
        if header[8:16] != salt:
            break
        pgno, db_size = struct.unpack(">II", header[:8])
        if pgno == 0 or pgno > 0xFFFFFFFE:
            break
        page = wal[offset + WAL_FRAME_HEADER_SIZE : offset + frame_size]
        state = _wal_checksum(page, endian, _wal_checksum(header[:8], endian, state))
        if state != struct.unpack(">II", header[16:24]):
            break
        pending[pgno] = page
        if db_size:
            committed.update(pending)
            pending.clear()
            committed = {n: p for n, p in committed.items() if n <= db_size}
            size = db_size
            committed_frames = (offset + frame_size - WAL_HEADER_SIZE) // frame_size
            commit_state = state

    meta.update(
        salt_hex=salt.hex(),
        endian=endian,
        committed_frames=committed_frames,
        db_size_pages=size,
        checksum_state=[commit_state[0], commit_state[1]],
    )
    return committed, meta


def _stat_pair(db_path: Path) -> tuple[list[int], list[int]]:
    st = db_path.stat()
    db_fp = [int(st.st_mtime_ns), int(st.st_size)]
    wal_path = Path(f"{db_path}-wal")
    try:
        wst = wal_path.stat()
        wal_fp = [int(wst.st_mtime_ns), int(wst.st_size)]
    except OSError:
        wal_fp = [0, 0]
    return db_fp, wal_fp


def _snapshot_paths(db_path: Path, key_sha256: str) -> tuple[Path, Path]:
    root = cache_dir()
    root.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(f"{db_path.resolve()}|{key_sha256}".encode("utf-8", errors="replace")).hexdigest()[:24]
    safe_stem = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in db_path.stem)[:48]
    snap = root / f"{safe_stem}_{digest}.sqlite"
    meta = root / f"{safe_stem}_{digest}.meta.json"
    return snap, meta


def _try_incremental_patch(
    db_path: Path,
    snap_path: Path,
    meta: dict[str, Any],
) -> dict[str, Any] | None:
    salt_hex = str(meta.get("salt_hex") or "")
    endian = str(meta.get("endian") or "")
    if not salt_hex or endian not in ("<", ">"):
        return None
    wal_path = Path(f"{db_path}-wal")
    try:
        wal_size = wal_path.stat().st_size
    except OSError:
        return None

    page_size = int(meta.get("page_size") or PAGE_SIZE)
    prev_frames = int(meta.get("committed_frames") or 0)
    prev_db_size = int(meta.get("db_size_pages") or 0)
    frame_size = WAL_FRAME_HEADER_SIZE + page_size
    prev_end = WAL_HEADER_SIZE + prev_frames * frame_size
    if wal_size < prev_end:
        return None

    salt = bytes.fromhex(salt_hex)
    try:
        with wal_path.open("rb") as wf:
            hdr = wf.read(WAL_HEADER_SIZE)
            parsed = _parse_wal_header(hdr, page_size)
            if parsed is None or parsed[0] != endian or parsed[1] != salt:
                return None
            wf.seek(prev_end)
            tail = wf.read()
    except OSError:
        return None

    if len(tail) < frame_size:
        return meta

    cs = meta.get("checksum_state") or [0, 0]
    state = (int(cs[0]), int(cs[1]))
    pending: dict[int, bytes] = {}
    delta: dict[int, bytes] = {}
    new_frames = prev_frames
    new_db_size = prev_db_size
    new_state = state
    idx = prev_frames

    for offset in range(0, len(tail) - frame_size + 1, frame_size):
        fh = tail[offset : offset + WAL_FRAME_HEADER_SIZE]
        if fh[8:16] != salt:
            break
        pgno, db_size = struct.unpack(">II", fh[:8])
        if pgno == 0 or pgno > 0xFFFFFFFE:
            return None
        page = tail[offset + WAL_FRAME_HEADER_SIZE : offset + frame_size]
        state = _wal_checksum(page, endian, _wal_checksum(fh[:8], endian, state))
        if state != struct.unpack(">II", fh[16:24]):
            return None
        idx += 1
        pending[pgno] = page
        if db_size:
            if db_size < new_db_size:
                return None
            delta.update(pending)
            pending.clear()
            new_db_size = db_size
            new_frames = idx
            new_state = state

    if not delta:
        return meta

    is_plain = bool(meta.get("is_plaintext"))
    enc_key = bytes.fromhex(str(meta.get("enc_key_hex") or ""))
    mac_key = bytes.fromhex(str(meta.get("mac_key_hex") or ""))
    plain_pages: dict[int, bytes] = {}
    for pgno, raw_page in delta.items():
        if is_plain:
            plain_pages[pgno] = raw_page
        else:
            if not hmac.compare_digest(raw_page[-HMAC_SIZE:], _compute_page_hmac(mac_key, raw_page, pgno)):
                return None
            plain_pages[pgno] = _decrypt_page(enc_key, raw_page, pgno)

    with snap_path.open("r+b") as sf:
        target = new_db_size * page_size
        sf.seek(0, os.SEEK_END)
        if sf.tell() < target:
            sf.truncate(target)
        for pgno, pbytes in plain_pages.items():
            sf.seek((pgno - 1) * page_size)
            sf.write(pbytes)
        sf.seek(28)
        sf.write(new_db_size.to_bytes(4, "big"))
        sf.flush()

    updated = dict(meta)
    updated["committed_frames"] = new_frames
    updated["db_size_pages"] = new_db_size
    updated["checksum_state"] = [new_state[0], new_state[1]]
    return updated


def ensure_readable_sqlite(db_path: Path, key_hex: str = "") -> Path:
    """Return a ready-to-query plaintext SQLite path for ``db_path``."""
    resolved = Path(db_path).expanduser().resolve(strict=True)
    with resolved.open("rb") as f:
        head = f.read(16)
    is_plain = head.startswith(SQLITE_HEADER)

    wal_path = Path(f"{resolved}-wal")
    if is_plain and not wal_path.exists():
        # Plaintext DB with no WAL -> query directly without copying.
        return resolved

    normalized_key = str(key_hex or "").strip().lower()
    if not is_plain and len(normalized_key) != 64:
        raise RuntimeError(f"数据库 {resolved.name} 已加密，需要 64 位十六进制密钥（请先执行 `wechat-cli init`）。")

    key_sha256 = hashlib.sha256(normalized_key.encode("ascii")).hexdigest() if normalized_key else "plain"
    snap_path, meta_path = _snapshot_paths(resolved, key_sha256)
    db_fp, wal_fp = _stat_pair(resolved)

    existing_meta: dict[str, Any] | None = None
    if snap_path.is_file() and meta_path.is_file():
        try:
            existing_meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            existing_meta = None

    if existing_meta is not None:
        if existing_meta.get("db_fp") == db_fp and existing_meta.get("wal_fp") == wal_fp:
            return snap_path
        if existing_meta.get("db_fp") == db_fp:
            patched = _try_incremental_patch(resolved, snap_path, existing_meta)
            if patched is not None:
                _, after_wal_fp = _stat_pair(resolved)
                patched["wal_fp"] = after_wal_fp
                meta_path.write_text(json.dumps(patched, ensure_ascii=False), encoding="utf-8")
                return snap_path

    # Full decrypt / WAL merge rebuild.
    raw_db = resolved.read_bytes()
    try:
        raw_wal = wal_path.read_bytes()
    except OSError:
        raw_wal = b""

    if is_plain:
        page_size = int.from_bytes(raw_db[16:18], "big")
        if page_size == 1:
            page_size = 65536
        base_pages = len(raw_db) // page_size
        committed, wal_meta = _collect_wal_committed(raw_wal, page_size, base_pages)
        total_pages = int(wal_meta["db_size_pages"])
        out = bytearray(raw_db[: min(base_pages, total_pages) * page_size])
        if len(out) < total_pages * page_size:
            out.extend(b"\x00" * (total_pages * page_size - len(out)))
        for pgno, pbytes in committed.items():
            out[(pgno - 1) * page_size : pgno * page_size] = pbytes
        if wal_meta["committed_frames"]:
            out[28:32] = total_pages.to_bytes(4, "big")
        enc_key_hex = ""
        mac_key_hex = ""
    else:
        page_size = PAGE_SIZE
        enc_key, mac_key = _resolve_keys_for_page1(bytes.fromhex(normalized_key), raw_db[:PAGE_SIZE])
        base_pages = len(raw_db) // PAGE_SIZE
        committed, wal_meta = _collect_wal_committed(raw_wal, PAGE_SIZE, base_pages)
        total_pages = int(wal_meta["db_size_pages"])
        merged = bytearray(raw_db[: min(base_pages, total_pages) * PAGE_SIZE])
        if len(merged) < total_pages * PAGE_SIZE:
            merged.extend(b"\x00" * (total_pages * PAGE_SIZE - len(merged)))
        for pgno, pbytes in committed.items():
            merged[(pgno - 1) * PAGE_SIZE : pgno * PAGE_SIZE] = pbytes

        out = bytearray(total_pages * PAGE_SIZE)
        for idx in range(total_pages):
            pgno = idx + 1
            page = bytes(merged[idx * PAGE_SIZE : (idx + 1) * PAGE_SIZE])
            out[idx * PAGE_SIZE : (idx + 1) * PAGE_SIZE] = _decrypt_page(enc_key, page, pgno)
        if wal_meta["committed_frames"]:
            out[28:32] = total_pages.to_bytes(4, "big")
        enc_key_hex = enc_key.hex()
        mac_key_hex = mac_key.hex()

    tmp_path = snap_path.with_name(f".{snap_path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        tmp_path.write_bytes(out)
        os.replace(tmp_path, snap_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass

    after_db_fp, after_wal_fp = _stat_pair(resolved)
    new_meta = {
        "db_fp": after_db_fp,
        "wal_fp": after_wal_fp,
        "is_plaintext": is_plain,
        "page_size": page_size,
        "enc_key_hex": enc_key_hex,
        "mac_key_hex": mac_key_hex,
        **wal_meta,
    }
    meta_path.write_text(json.dumps(new_meta, ensure_ascii=False), encoding="utf-8")
    return snap_path


def query_sqlite(
    db_path: Path,
    sql: str,
    params: tuple[Any, ...] = (),
    *,
    key_hex: str = "",
    max_rows: int = 100_000,
) -> list[dict[str, Any]]:
    readable = ensure_readable_sqlite(db_path, key_hex=key_hex)
    conn = sqlite3.connect(readable.as_uri() + "?mode=ro", uri=True, timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.execute(sql, params)
        rows = cur.fetchmany(max_rows)
        return [dict(row) for row in rows]
    finally:
        conn.close()
