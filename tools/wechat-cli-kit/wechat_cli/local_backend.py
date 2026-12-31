"""Standalone local backend querying WeChat 4.x SQLite/SQLCipher databases directly."""

from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from .config import load_config
from .crypto_wal import query_sqlite


def _maybe_decompress(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, memoryview):
        value = value.tobytes()
    if not isinstance(value, (bytes, bytearray)):
        return str(value)
    raw = bytes(value)
    if not raw:
        return ""
    # zstd frame magic: 28 b5 2f fd
    if raw[:4] == b"\x28\xb5\x2f\xfd":
        try:
            import zstandard as zstd

            dctx = zstd.ZstdDecompressor()
            raw = dctx.decompress(raw, max_output_size=4 * 1024 * 1024)
        except Exception:
            return raw.decode("utf-8", errors="replace")
    return raw.decode("utf-8", errors="replace")


def _render_type_from_local_type(local_type: int) -> str:
    mapping = {
        1: "text",
        3: "image",
        34: "voice",
        42: "card",
        43: "video",
        47: "emoji",
        48: "location",
        49: "app",
        50: "voip",
        10000: "system",
        10002: "system",
    }
    return mapping.get(local_type, f"type_{local_type}")


def _clean_message_text(local_type: int, raw_text: str) -> str:
    text = raw_text.strip()
    if local_type == 1:
        return text
    if local_type == 49 and "<title>" in text:
        m = re.search(r"<title>(.*?)</title>", text, re.S)
        if m:
            return m.group(1).strip()
    if local_type == 10000:
        return re.sub(r"<[^>]+>", "", text).strip()
    return text


class LocalBackend:
    mode = "local"

    def __init__(self) -> None:
        self._cfg = load_config()

    def _account_entry(self, requested: str | None) -> tuple[str, dict[str, Any]]:
        accounts = self._cfg.get("accounts") or {}
        if not accounts:
            raise RuntimeError(
                "未配置本地账号且未检测到运行中的桌面版。\n"
                "请先运行 `wechat-cli init --db-storage <db_storage路径> --key <64位密钥>` "
                "或 `wechat-cli init --from-keys-file <account_keys.json>`。"
            )
        name = str(requested or "").strip() or str(self._cfg.get("default_account") or "").strip()
        if not name or name not in accounts:
            name = next(iter(accounts.keys()))
        return name, dict(accounts[name])

    def _locate_db(self, entry: dict[str, Any], *rel_candidates: str) -> tuple[Path, str]:
        db_storage = str(entry.get("db_storage") or "").strip()
        db_key = str(entry.get("db_key") or "").strip()
        decrypted_dir = str(entry.get("decrypted_dir") or "").strip()

        if db_storage:
            root = Path(db_storage)
            for rel in rel_candidates:
                p = root / rel
                if p.is_file():
                    return p, db_key
        if decrypted_dir:
            droot = Path(decrypted_dir)
            for rel in rel_candidates:
                p = droot / Path(rel).name
                if p.is_file():
                    return p, ""
        raise RuntimeError(f"找不到数据库文件：{', '.join(rel_candidates)}")

    def _message_dbs(self, entry: dict[str, Any], username: str = "") -> list[tuple[Path, str]]:
        results: list[tuple[Path, str]] = []
        db_storage = str(entry.get("db_storage") or "").strip()
        db_key = str(entry.get("db_key") or "").strip()
        decrypted_dir = str(entry.get("decrypted_dir") or "").strip()

        if db_storage:
            msg_dir = Path(db_storage) / "message"
            if msg_dir.is_dir():
                normal = sorted(
                    (p for p in msg_dir.iterdir() if p.is_file() and re.fullmatch(r"message(?:_\d+)?\.db", p.name, re.I)),
                    key=lambda x: x.name.lower(),
                )
                biz = sorted(
                    (p for p in msg_dir.iterdir() if p.is_file() and re.fullmatch(r"biz_message(?:_\d+)?\.db", p.name, re.I)),
                    key=lambda x: x.name.lower(),
                )
                ordered = biz + normal if username.startswith("gh_") else normal + biz
                results.extend((p, db_key) for p in ordered)
        if not results and decrypted_dir:
            droot = Path(decrypted_dir)
            if droot.is_dir():
                normal = sorted(
                    (p for p in droot.iterdir() if p.is_file() and re.fullmatch(r"message(?:_\d+)?\.db", p.name, re.I)),
                    key=lambda x: x.name.lower(),
                )
                biz = sorted(
                    (p for p in droot.iterdir() if p.is_file() and re.fullmatch(r"biz_message(?:_\d+)?\.db", p.name, re.I)),
                    key=lambda x: x.name.lower(),
                )
                ordered = biz + normal if username.startswith("gh_") else normal + biz
                results.extend((p, "") for p in ordered)
        return results

    def _contact_map(self, entry: dict[str, Any]) -> dict[str, dict[str, Any]]:
        try:
            db_path, key = self._locate_db(entry, "contact/contact.db", "contact.db")
            rows = query_sqlite(db_path, "SELECT * FROM contact", key_hex=key)
        except Exception:
            return {}
        out: dict[str, dict[str, Any]] = {}
        for row in rows:
            uname = str(row.get("username") or row.get("user_name") or "").strip()
            if uname:
                out[uname] = row
        return out

    @staticmethod
    def _display_name(row: dict[str, Any] | None, fallback: str) -> str:
        if not row:
            return fallback
        for key in ("remark", "nick_name", "nickname", "alias"):
            val = str(row.get(key) or "").strip()
            if val:
                return val
        return fallback

    def health(self) -> dict[str, Any]:
        accounts = self._cfg.get("accounts") or {}
        return {
            "mode": "local",
            "status": "healthy" if accounts else "unconfigured",
            "service": "wechat-cli (standalone local)",
            "configuredAccounts": list(accounts.keys()),
        }

    def list_accounts(self) -> dict[str, Any]:
        accounts = self._cfg.get("accounts") or {}
        items = []
        for name, entry in accounts.items():
            items.append(
                {
                    "account": name,
                    "wxid": re.sub(r"_[0-9a-fA-F]{4}$", "", name),
                    "keysReady": bool(entry.get("db_key") or entry.get("decrypted_dir")),
                    "realtimeAvailable": bool(entry.get("db_storage") and entry.get("db_key")),
                    "source": "local-wal" if entry.get("db_storage") else "local-decrypted",
                }
            )
        return {
            "mode": "local",
            "defaultAccount": self._cfg.get("default_account") or (items[0]["account"] if items else ""),
            "accounts": items,
        }

    def resolve_account(self, requested: str | None) -> str:
        name, _ = self._account_entry(requested)
        return name

    def resolve_username(self, account: str, target: str, source: str | None = None) -> str:
        raw = str(target or "").strip()
        if not raw:
            raise RuntimeError("请提供会话 username（wxid / 群ID）或联系人名称。")
        if raw.startswith("wxid_") or raw.endswith("@chatroom") or raw.endswith("@openim") or raw.startswith("gh_"):
            return raw

        _, entry = self._account_entry(account)
        cmap = self._contact_map(entry)
        needle = raw.lower()
        matches: list[tuple[str, str]] = []
        for uname, row in cmap.items():
            display = self._display_name(row, uname)
            nick = str(row.get("nick_name") or row.get("nickname") or "").strip()
            if raw in (uname, display, nick):
                return uname
            if needle in display.lower() or needle in nick.lower() or needle in uname.lower():
                matches.append((uname, display))
        if len(matches) == 1:
            return matches[0][0]
        if len(matches) > 1:
            preview = "\n".join(f"  - {u} ({d})" for u, d in matches[:10])
            raise RuntimeError(f"名称 {raw!r} 匹配到多个联系人，请改用精确 username：\n{preview}")
        return raw

    def list_sessions(
        self,
        account: str,
        *,
        limit: int = 30,
        query: str | None = None,
        include_hidden: bool = False,
        include_official: bool = False,
        source: str | None = None,
    ) -> dict[str, Any]:
        acc, entry = self._account_entry(account)
        db_path, key = self._locate_db(entry, "session/session.db", "session.db")
        rows = query_sqlite(
            db_path,
            "SELECT * FROM SessionTable ORDER BY sort_timestamp DESC",
            key_hex=key,
        )
        cmap = self._contact_map(entry)
        q = (query or "").strip().lower()
        sessions: list[dict[str, Any]] = []
        for row in rows:
            uname = str(row.get("username") or "").strip()
            if not uname:
                continue
            if not include_official and uname.startswith("gh_"):
                continue
            if not include_hidden and uname.startswith(("notifymessage", "brandsession", "newsapp")):
                continue
            display = self._display_name(cmap.get(uname), uname)
            summary = _maybe_decompress(row.get("summary") or row.get("last_msg_content") or "")
            if q and q not in display.lower() and q not in uname.lower() and q not in summary.lower():
                continue
            sessions.append(
                {
                    "username": uname,
                    "displayName": display,
                    "lastTimestamp": int(row.get("last_timestamp") or row.get("sort_timestamp") or 0),
                    "unreadCount": int(row.get("unread_count") or 0),
                    "lastMessage": summary,
                }
            )
            if len(sessions) >= limit:
                break
        return {
            "mode": "local",
            "account": acc,
            "source": "local-wal",
            "count": len(sessions),
            "sessions": sessions,
        }

    def list_contacts(
        self,
        account: str,
        *,
        query: str | None = None,
        limit: int = 50,
        source: str | None = None,
    ) -> dict[str, Any]:
        acc, entry = self._account_entry(account)
        cmap = self._contact_map(entry)
        q = (query or "").strip().lower()
        contacts: list[dict[str, Any]] = []
        for uname, row in cmap.items():
            remark = str(row.get("remark") or "").strip()
            nick = str(row.get("nick_name") or row.get("nickname") or "").strip()
            display = remark or nick or uname
            if q and q not in display.lower() and q not in nick.lower() and q not in uname.lower():
                continue
            ctype = "group" if uname.endswith("@chatroom") else ("official" if uname.startswith("gh_") else "friend")
            contacts.append(
                {
                    "username": uname,
                    "displayName": display,
                    "remark": remark,
                    "nickname": nick,
                    "contactType": ctype,
                }
            )
            if limit > 0 and len(contacts) >= limit:
                break
        return {
            "mode": "local",
            "account": acc,
            "count": len(contacts),
            "contacts": contacts,
        }

    def list_messages(
        self,
        account: str,
        chat: str,
        *,
        limit: int = 30,
        offset: int = 0,
        order: str = "asc",
        render_types: str | None = None,
        source: str | None = None,
    ) -> dict[str, Any]:
        acc, entry = self._account_entry(account)
        username = self.resolve_username(acc, chat, source=source)
        table_name = "Msg_" + hashlib.md5(username.encode("utf-8")).hexdigest()
        cmap = self._contact_map(entry)
        self_wxid = re.sub(r"_[0-9a-fA-F]{4}$", "", acc)
        allowed_types = {t.strip().lower() for t in (render_types or "").split(",") if t.strip()}

        all_msgs: list[dict[str, Any]] = []
        for db_path, key in self._message_dbs(entry, username):
            try:
                found = query_sqlite(
                    db_path,
                    "SELECT name FROM sqlite_master WHERE type='table' AND lower(name)=lower(?) LIMIT 1",
                    (table_name,),
                    key_hex=key,
                )
            except Exception:
                continue
            if not found:
                continue
            actual_table = str(found[0]["name"])
            sql = (
                "SELECT m.local_id, m.server_id, m.local_type, m.sort_seq, m.create_time, "
                "m.message_content, m.compress_content, n.user_name AS sender_username "
                f'FROM "{actual_table}" m LEFT JOIN Name2Id n ON m.real_sender_id = n.rowid '
                "ORDER BY m.create_time DESC, m.sort_seq DESC, m.local_id DESC LIMIT ?"
            )
            try:
                rows = query_sqlite(db_path, sql, (offset + limit + 50,), key_hex=key)
            except Exception:
                continue
            for r in rows:
                ltype = int(r.get("local_type") or 0)
                rtype = _render_type_from_local_type(ltype)
                if allowed_types and rtype not in allowed_types:
                    continue
                raw_content = _maybe_decompress(r.get("message_content")) or _maybe_decompress(r.get("compress_content"))
                sender_uname = str(r.get("sender_username") or "").strip()
                is_sent = bool(sender_uname and sender_uname == self_wxid)
                content = _clean_message_text(ltype, raw_content)
                # In group chats, text may be prefixed with "<wxid>:\n".
                if username.endswith("@chatroom") and ":\n" in content and not sender_uname:
                    prefix, rest = content.split(":\n", 1)
                    if len(prefix) < 64 and "\n" not in prefix:
                        sender_uname = prefix.strip()
                        content = rest
                sender_display = (
                    "我"
                    if is_sent
                    else self._display_name(cmap.get(sender_uname), sender_uname or username)
                )
                all_msgs.append(
                    {
                        "id": str(r.get("server_id") or r.get("local_id") or ""),
                        "localId": int(r.get("local_id") or 0),
                        "createTime": int(r.get("create_time") or 0),
                        "sortSeq": int(r.get("sort_seq") or 0),
                        "renderType": rtype,
                        "isSent": is_sent,
                        "senderUsername": sender_uname,
                        "senderDisplayName": sender_display,
                        "content": content,
                    }
                )

        all_msgs.sort(key=lambda m: (m["createTime"], m["sortSeq"], m["localId"]), reverse=True)
        has_more = len(all_msgs) > offset + limit
        sliced = all_msgs[offset : offset + limit]
        if order == "asc":
            sliced.reverse()
        return {
            "mode": "local",
            "account": acc,
            "username": username,
            "total": len(all_msgs),
            "hasMore": has_more,
            "count": len(sliced),
            "messages": sliced,
        }

    def search_messages(
        self,
        account: str,
        query: str,
        *,
        chat: str | None = None,
        limit: int = 30,
        offset: int = 0,
        start_time: int | None = None,
        end_time: int | None = None,
        render_types: str | None = None,
        source: str | None = None,
    ) -> dict[str, Any]:
        acc, entry = self._account_entry(account)
        target_username = self.resolve_username(acc, chat, source=source) if chat else None
        cmap = self._contact_map(entry)
        hash_to_user = {hashlib.md5(u.encode("utf-8")).hexdigest().lower(): u for u in cmap}
        self_wxid = re.sub(r"_[0-9a-fA-F]{4}$", "", acc)
        needle = query.strip().lower()
        hits: list[dict[str, Any]] = []

        for db_path, key in self._message_dbs(entry, target_username or ""):
            if target_username:
                tables = ["Msg_" + hashlib.md5(target_username.encode("utf-8")).hexdigest()]
            else:
                try:
                    trows = query_sqlite(
                        db_path,
                        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'Msg_%'",
                        key_hex=key,
                    )
                    tables = [str(r["name"]) for r in trows]
                except Exception:
                    continue

            for tname in tables:
                t_hash = tname[4:].lower() if tname.lower().startswith("msg_") else ""
                chat_uname = target_username or hash_to_user.get(t_hash, tname)
                where = ["1=1"]
                params: list[Any] = []
                if start_time:
                    where.append("m.create_time >= ?")
                    params.append(int(start_time))
                if end_time:
                    where.append("m.create_time <= ?")
                    params.append(int(end_time))
                sql = (
                    "SELECT m.local_id, m.local_type, m.create_time, m.message_content, "
                    "m.compress_content, n.user_name AS sender_username "
                    f'FROM "{tname}" m LEFT JOIN Name2Id n ON m.real_sender_id = n.rowid '
                    f"WHERE {' AND '.join(where)} ORDER BY m.create_time DESC LIMIT 400"
                )
                try:
                    rows = query_sqlite(db_path, sql, tuple(params), key_hex=key)
                except Exception:
                    continue
                for r in rows:
                    ltype = int(r.get("local_type") or 0)
                    raw = _maybe_decompress(r.get("message_content")) or _maybe_decompress(r.get("compress_content"))
                    content = _clean_message_text(ltype, raw)
                    if needle not in content.lower():
                        continue
                    sender_uname = str(r.get("sender_username") or "").strip()
                    is_sent = bool(sender_uname and sender_uname == self_wxid)
                    hits.append(
                        {
                            "username": chat_uname,
                            "sessionDisplayName": self._display_name(cmap.get(chat_uname), chat_uname),
                            "createTime": int(r.get("create_time") or 0),
                            "isSent": is_sent,
                            "senderDisplayName": "我" if is_sent else self._display_name(cmap.get(sender_uname), sender_uname),
                            "content": content,
                        }
                    )
                    if len(hits) >= offset + limit:
                        break
                if len(hits) >= offset + limit:
                    break
            if len(hits) >= offset + limit:
                break

        hits.sort(key=lambda h: h["createTime"], reverse=True)
        sliced = hits[offset : offset + limit]
        return {
            "mode": "local",
            "account": acc,
            "query": query,
            "username": target_username,
            "total": len(hits),
            "count": len(sliced),
            "hits": sliced,
        }

    def list_sns(
        self,
        account: str,
        *,
        user: str | None = None,
        query: str | None = None,
        limit: int = 20,
        offset: int = 0,
        source: str | None = None,
    ) -> dict[str, Any]:
        acc, entry = self._account_entry(account)
        target_user = self.resolve_username(acc, user, source=source) if user else None
        db_path, key = self._locate_db(entry, "sns/sns.db", "sns.db")
        cmap = self._contact_map(entry)

        where = ["content IS NOT NULL", "content != ''"]
        params: list[Any] = []
        if target_user:
            where.append("user_name = ?")
            params.append(target_user)
        if query:
            where.append("content LIKE ?")
            params.append(f"%{query.strip()}%")
        sql = f"SELECT tid, user_name, content FROM SnsTimeLine WHERE {' AND '.join(where)} ORDER BY tid DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        rows = query_sqlite(db_path, sql, tuple(params), key_hex=key)

        posts: list[dict[str, Any]] = []
        for r in rows:
            uname = str(r.get("user_name") or "").strip()
            raw_xml = _maybe_decompress(r.get("content"))
            desc = ""
            ctime = 0
            try:
                root = ET.fromstring(raw_xml)
                desc = (root.findtext(".//contentDesc") or "").strip()
                ctime = int(root.findtext(".//createTime") or 0)
            except Exception:
                desc = re.sub(r"<[^>]+>", " ", raw_xml).strip()[:200]
            posts.append(
                {
                    "tid": str(r.get("tid") or ""),
                    "username": uname,
                    "displayName": self._display_name(cmap.get(uname), uname),
                    "createTime": ctime,
                    "contentDesc": desc,
                    "media": [],
                }
            )
        return {
            "mode": "local",
            "account": acc,
            "count": len(posts),
            "timeline": posts,
        }

    def _media_dbs(self, entry: dict[str, Any]) -> list[tuple[Path, str]]:
        out: list[tuple[Path, str]] = []
        db_storage = str(entry.get("db_storage") or "").strip()
        db_key = str(entry.get("db_key") or "").strip()
        decrypted_dir = str(entry.get("decrypted_dir") or "").strip()
        if db_storage:
            mdir = Path(db_storage) / "media"
            if mdir.is_dir():
                out.extend(
                    (p, db_key)
                    for p in sorted(mdir.iterdir(), key=lambda x: x.name.lower())
                    if p.is_file() and re.fullmatch(r"media(?:_\d+)?\.db", p.name, re.I)
                )
        if not out and decrypted_dir:
            droot = Path(decrypted_dir)
            if droot.is_dir():
                out.extend(
                    (p, "")
                    for p in sorted(droot.iterdir(), key=lambda x: x.name.lower())
                    if p.is_file() and re.fullmatch(r"media(?:_\d+)?\.db", p.name, re.I)
                )
        return out

    def voice_status(self) -> dict[str, Any]:
        has_pilk = False
        has_whisper = False
        try:
            import pilk  # noqa: F401
            has_pilk = True
        except ImportError:
            pass
        try:
            import faster_whisper  # noqa: F401
            has_whisper = True
        except ImportError:
            pass
        return {
            "mode": "local",
            "available": bool(has_pilk and has_whisper),
            "pilkInstalled": has_pilk,
            "fasterWhisperInstalled": has_whisper,
            "hint": "" if (has_pilk and has_whisper) else "独立本地语音转写需要可选依赖：pip install 'wechat-data-cli[voice]'（或启动桌面版自动走 API 模式）。",
        }

    def transcribe_voice(
        self,
        account: str,
        chat: str,
        *,
        server_id: int | None = None,
        force: bool = False,
        source: str | None = None,
    ) -> dict[str, Any]:
        import tempfile
        import wave

        st = self.voice_status()
        if not st["available"]:
            raise RuntimeError(st["hint"])

        acc, entry = self._account_entry(account)
        username = self.resolve_username(acc, chat, source=source)
        target_sid = int(server_id or 0)
        picked_msg: dict[str, Any] | None = None
        if target_sid <= 0:
            res = self.list_messages(acc, username, limit=50, order="desc", render_types="voice")
            msgs = res.get("messages") or []
            if not msgs:
                raise RuntimeError(f"未在会话 {username} 最近消息中找到语音消息。")
            picked_msg = msgs[0]
            target_sid = int(picked_msg.get("id") or 0)

        voice_blob: bytes | None = None
        for db_path, key in self._media_dbs(entry):
            try:
                rows = query_sqlite(
                    db_path,
                    "SELECT voice_data FROM VoiceInfo WHERE svr_id = ? LIMIT 1",
                    (target_sid,),
                    key_hex=key,
                )
            except Exception:
                continue
            if rows and rows[0].get("voice_data"):
                voice_blob = bytes(rows[0]["voice_data"])
                break
        if not voice_blob:
            raise RuntimeError(f"在本地 media_*.db 中未找到 server_id={target_sid} 的语音数据。")

        import pilk
        from faster_whisper import WhisperModel

        with tempfile.TemporaryDirectory(prefix="wechat-cli-voice-") as td:
            silk_path = Path(td) / "voice.silk"
            pcm_path = Path(td) / "voice.pcm"
            wav_path = Path(td) / "voice.wav"
            # Strip leading 0x02 byte if present in WeChat SILK payload.
            raw = voice_blob[1:] if voice_blob[:1] == b"\x02" and voice_blob[1:10] == b"#!SILK_V3" else voice_blob
            silk_path.write_bytes(raw)
            pilk.decode(str(silk_path), str(pcm_path), pcm_rate=24000)
            pcm_bytes = pcm_path.read_bytes()
            with wave.open(str(wav_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(24000)
                wf.writeframes(pcm_bytes)

            model_name = "small"
            model = WhisperModel(model_name, device="cpu", compute_type="int8")
            segments, info = model.transcribe(str(wav_path), language="zh")
            text = "".join(seg.text for seg in segments).strip()

        return {
            "mode": "local",
            "account": acc,
            "username": username,
            "serverId": str(target_sid),
            "createTime": (picked_msg or {}).get("createTime"),
            "result": {
                "text": text,
                "language": getattr(info, "language", "zh"),
                "model": model_name,
            },
        }
