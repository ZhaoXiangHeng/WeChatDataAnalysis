"""Zero-dependency HTTP backend talking to a running WeChatDataAnalysis API."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


class ApiUnavailableError(RuntimeError):
    """Raised when the local WeChatDataAnalysis API server is not reachable."""


class ApiBackend:
    mode = "api"

    def __init__(self, base_url: str, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        # Disable ambient HTTP proxies for localhost calls.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _get(self, path: str, params: dict[str, Any] | None = None, *, timeout: float | None = None) -> Any:
        cleaned = {
            k: ("true" if v is True else "false" if v is False else str(v))
            for k, v in (params or {}).items()
            if v is not None and v != ""
        }
        url = f"{self.base_url}{path}"
        if cleaned:
            url += "?" + urllib.parse.urlencode(cleaned)
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        try:
            with self._opener.open(req, timeout=timeout or self.timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace").strip()
            detail = body
            try:
                parsed = json.loads(body)
                detail = str(parsed.get("detail") or parsed.get("message") or body)
            except Exception:
                pass
            raise RuntimeError(f"API {path} 返回 HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ApiUnavailableError(f"无法连接本地后端 {self.base_url}: {exc}") from exc

    def _post(self, path: str, body: dict[str, Any], *, timeout: float | None = None) -> Any:
        url = f"{self.base_url}{path}"
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            method="POST",
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
        try:
            with self._opener.open(req, timeout=timeout or max(self.timeout, 180.0)) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            body_text = exc.read().decode("utf-8", errors="replace").strip()
            detail = body_text
            try:
                parsed = json.loads(body_text)
                d = parsed.get("detail")
                if isinstance(d, dict):
                    detail = str(d.get("message") or d.get("code") or body_text)
                else:
                    detail = str(d or parsed.get("message") or body_text)
            except Exception:
                pass
            raise RuntimeError(f"API {path} 返回 HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ApiUnavailableError(f"无法连接本地后端 {self.base_url}: {exc}") from exc

    def is_available(self, probe_timeout: float = 0.45) -> bool:
        try:
            data = self._get("/api/health", timeout=probe_timeout)
            return isinstance(data, dict) and str(data.get("status") or "") == "healthy"
        except Exception:
            return False

    def health(self) -> dict[str, Any]:
        data = self._get("/api/health")
        return {
            "mode": "api",
            "status": data.get("status", "unknown"),
            "service": data.get("service", "WeChatDataAnalysis"),
            "apiBase": self.base_url,
        }

    def list_accounts(self) -> dict[str, Any]:
        data = self._get("/api/chat/accounts")
        infos = data.get("accountInfos") or data.get("items") or []
        accounts = []
        for info in infos:
            accounts.append(
                {
                    "account": info.get("account") or info.get("name"),
                    "wxid": info.get("nativeWxid") or info.get("selfUsername") or "",
                    "keysReady": bool(info.get("keysReady")),
                    "realtimeAvailable": bool(info.get("realtimeAvailable")),
                    "source": (info.get("dataSourceStatus") or {}).get("activeSource")
                    or info.get("defaultSource")
                    or "auto",
                }
            )
        return {
            "mode": "api",
            "defaultAccount": data.get("default_account")
            or data.get("default_switchable_account")
            or (accounts[0]["account"] if accounts else ""),
            "accounts": accounts,
        }

    def resolve_account(self, requested: str | None) -> str:
        if requested and str(requested).strip():
            return str(requested).strip()
        info = self.list_accounts()
        acc = info.get("defaultAccount")
        if not acc:
            raise RuntimeError("未找到可用的已解密微信账号。")
        return str(acc)

    def resolve_username(self, account: str, target: str, source: str | None = None) -> str:
        raw = str(target or "").strip()
        if not raw:
            raise RuntimeError("请提供会话 username（wxid / 群ID）或联系人名称。")
        if raw.startswith("wxid_") or raw.endswith("@chatroom") or raw.endswith("@openim") or raw.startswith("gh_"):
            return raw

        matches: list[tuple[str, str]] = []
        seen: set[str] = set()
        needle = raw.lower()

        try:
            sess = self.list_sessions(account, limit=400, include_hidden=True, source=source)["sessions"]
            for item in sess:
                uname = str(item.get("username") or "").strip()
                if not uname or uname in seen:
                    continue
                display = str(
                    item.get("displayName")
                    or item.get("name")
                    or item.get("remark")
                    or item.get("nickname")
                    or ""
                ).strip()
                if raw == uname or raw == display:
                    return uname
                if needle in display.lower() or needle in uname.lower():
                    seen.add(uname)
                    matches.append((uname, display or uname))
        except Exception:
            pass

        if len(matches) == 1:
            return matches[0][0]

        try:
            contacts = self.list_contacts(account, query=raw, limit=20, source=source)["contacts"]
            for item in contacts:
                uname = str(item.get("username") or "").strip()
                if not uname or uname in seen:
                    continue
                display = str(
                    item.get("displayName")
                    or item.get("remark")
                    or item.get("nickname")
                    or item.get("name")
                    or ""
                ).strip()
                if raw == uname or raw == display:
                    return uname
                seen.add(uname)
                matches.append((uname, display or uname))
        except Exception:
            pass

        if len(matches) == 1:
            return matches[0][0]
        if len(matches) > 1:
            preview = "\n".join(f"  - {u} ({d})" for u, d in matches[:10])
            raise RuntimeError(f"名称 {raw!r} 匹配到多个会话/联系人，请改用精确 username：\n{preview}")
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
        data = self._get(
            "/api/chat/sessions",
            {
                "account": account,
                "limit": max(limit, 200) if query else limit,
                "include_hidden": include_hidden,
                "include_official": include_official,
                "source": source,
            },
        )
        sessions = data.get("sessions") or data.get("items") or []
        if query:
            q = query.strip().lower()
            sessions = [
                s
                for s in sessions
                if q in str(s.get("displayName") or s.get("name") or "").lower()
                or q in str(s.get("username") or "").lower()
                or q in str(s.get("lastMessage") or "").lower()
            ][:limit]
        return {
            "mode": "api",
            "account": account,
            "source": data.get("source") or (data.get("dataSourceStatus") or {}).get("activeSource"),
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
        data = self._get(
            "/api/chat/contacts",
            {"account": account, "keyword": query, "source": source},
        )
        contacts = data.get("contacts") or data.get("items") or []
        if limit > 0:
            contacts = contacts[:limit]
        return {
            "mode": "api",
            "account": account,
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
        username = self.resolve_username(account, chat, source=source)
        data = self._get(
            "/api/chat/messages",
            {
                "account": account,
                "username": username,
                "limit": limit,
                "offset": offset,
                "order": order,
                "render_types": render_types,
                "source": source,
            },
        )
        messages = data.get("messages") or data.get("items") or []
        return {
            "mode": "api",
            "account": account,
            "username": username,
            "total": data.get("total"),
            "hasMore": data.get("hasMore"),
            "count": len(messages),
            "messages": messages,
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
        username = self.resolve_username(account, chat, source=source) if chat else None
        data = self._get(
            "/api/chat/search",
            {
                "account": account,
                "q": query,
                "username": username,
                "limit": limit,
                "offset": offset,
                "start_time": start_time,
                "end_time": end_time,
                "render_types": render_types,
                "source": source,
            },
        )
        hits = data.get("hits") or data.get("messages") or data.get("items") or []
        return {
            "mode": "api",
            "account": account,
            "query": query,
            "username": username,
            "total": data.get("total"),
            "count": len(hits),
            "hits": hits,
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
        usernames = self.resolve_username(account, user, source=source) if user else None
        data = self._get(
            "/api/sns/timeline",
            {
                "account": account,
                "limit": limit,
                "offset": offset,
                "usernames": usernames,
                "keyword": query,
                "source": source or "auto",
            },
        )
        items = data.get("timeline") or data.get("items") or data.get("posts") or []
        return {
            "mode": "api",
            "account": account,
            "count": len(items),
            "timeline": items,
        }

    def voice_status(self) -> dict[str, Any]:
        data = self._get("/api/chat/media/voice/transcription/status")
        return {"mode": "api", **data}

    def transcribe_voice(
        self,
        account: str,
        chat: str,
        *,
        server_id: int | None = None,
        force: bool = False,
        source: str | None = None,
    ) -> dict[str, Any]:
        username = self.resolve_username(account, chat, source=source)
        target_sid = int(server_id or 0)
        picked_msg: dict[str, Any] | None = None
        if target_sid <= 0:
            res = self.list_messages(
                account,
                username,
                limit=50,
                order="desc",
                render_types="voice",
                source=source,
            )
            msgs = res.get("messages") or []
            if not msgs:
                raise RuntimeError(f"未在会话 {username} 最近消息中找到语音消息。")
            picked_msg = msgs[0]
            target_sid = int(picked_msg.get("serverId") or picked_msg.get("serverIdStr") or 0)
            if target_sid <= 0:
                raise RuntimeError("找到的语音消息缺少有效的 serverId，无法转写。")

        data = self._post(
            "/api/chat/media/voice/transcription",
            {
                "account": account,
                "server_id": target_sid,
                "force": bool(force),
            },
            timeout=300.0,
        )
        return {
            "mode": "api",
            "account": account,
            "username": username,
            "serverId": str(target_sid),
            "createTime": (picked_msg or {}).get("createTime"),
            "result": data,
        }

    def get_keys(self, account: str) -> dict[str, Any]:
        data = self._get("/api/keys", {"account": account})
        return {"mode": "api", "account": account, **data}

    def list_favorites(
        self,
        account: str,
        *,
        query: str = "",
        kind: str = "all",
        limit: int = 30,
        offset: int = 0,
        source: str | None = None,
    ) -> dict[str, Any]:
        data = self._get(
            "/api/favorites",
            {
                "account": account,
                "q": query,
                "kind": kind,
                "limit": limit,
                "offset": offset,
                "source": source if source in {"realtime", "decrypted"} else "realtime",
            },
        )
        items = data.get("items") or data.get("favorites") or []
        return {
            "mode": "api",
            "account": account,
            "total": data.get("total", len(items)),
            "count": len(items),
            "items": items,
        }

    def list_biz(self, account: str, *, source: str | None = None) -> dict[str, Any]:
        data = self._get("/api/biz/list", {"account": account, "source": source})
        items = data.get("data") or data.get("items") or data.get("accounts") or data.get("list") or []
        return {"mode": "api", "account": account, "total": data.get("total", len(items)), "count": len(items), "items": items}

    def list_payments(
        self,
        account: str,
        *,
        limit: int = 30,
        offset: int = 0,
        source: str | None = None,
    ) -> dict[str, Any]:
        data = self._get(
            "/api/biz/pay_records",
            {"account": account, "limit": limit, "offset": offset, "source": source},
        )
        items = data.get("data") or data.get("records") or data.get("items") or data.get("messages") or []
        return {"mode": "api", "account": account, "count": len(items), "hasMore": bool(data.get("hasMore")), "records": items}

    def get_wrapped(
        self,
        account: str,
        *,
        year: int | None = None,
        meta_only: bool = False,
        refresh: bool = False,
    ) -> dict[str, Any]:
        path = "/api/wrapped/annual/meta" if meta_only else "/api/wrapped/annual"
        data = self._get(
            path,
            {"account": account, "year": year, "refresh": refresh},
            timeout=120.0,
        )
        return {"mode": "api", "account": account, **data}

    def export_chat(
        self,
        account: str,
        chat: str,
        *,
        fmt: str = "html",
        output_dir: str = "",
        source: str | None = None,
    ) -> dict[str, Any]:
        username = self.resolve_username(account, chat, source=source)
        body: dict[str, Any] = {
            "account": account,
            "scope": "selected",
            "usernames": [username],
            "format": fmt,
        }
        if output_dir:
            body["output_dir"] = output_dir
        data = self._post("/api/chat/exports", body, timeout=60.0)
        return {"mode": "api", "account": account, "username": username, **data}
