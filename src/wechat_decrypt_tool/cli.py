"""Read-only CLI for querying local WeChatDataAnalysis backend APIs.

Designed for both human terminal usage and AI coding agents (with ``--json``).
All commands talk to the locally running FastAPI server (default
``http://127.0.0.1:10392``), reusing the incremental WAL pure-Python realtime
reader without locking SQLite files.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
from typing import Any

import httpx


def _default_api_base() -> str:
    explicit = str(os.environ.get("WECHAT_TOOL_API_BASE", "") or "").strip()
    if explicit:
        return explicit.rstrip("/")
    port = str(os.environ.get("WECHAT_TOOL_PORT", "10392") or "10392").strip()
    host = str(os.environ.get("WECHAT_TOOL_HOST", "127.0.0.1") or "127.0.0.1").strip()
    if host in {"0.0.0.0", "::"}:
        host = "127.0.0.1"
    return f"http://{host}:{port}"


def _fmt_ts(value: Any) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped.isdigit():
            return stripped
        value = int(stripped)
    try:
        ts = float(value)
    except (TypeError, ValueError):
        return str(value)
    if ts <= 0:
        return ""
    if ts > 1e12:
        ts /= 1000.0
    try:
        return _dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
    except (OSError, OverflowError, ValueError):
        return str(value)


def _one_line(text: Any, max_len: int = 120) -> str:
    s = " ".join(str(text or "").split())
    if len(s) > max_len:
        return s[: max_len - 1] + "…"
    return s


def _print_json(data: Any) -> None:
    sys.stdout.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


class _ApiClient:
    def __init__(self, base_url: str, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self._client = httpx.Client(base_url=self.base_url, timeout=timeout, trust_env=False)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> _ApiClient:
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        cleaned = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
        try:
            resp = self._client.get(path, params=cleaned)
        except httpx.ConnectError as exc:
            raise RuntimeError(
                f"无法连接本地后端 {self.base_url}。请先启动桌面版 (`npm --prefix desktop run dev`) "
                f"或后端 (`uv run --no-sync main.py`)。"
            ) from exc
        except httpx.HTTPError as exc:
            raise RuntimeError(f"请求 {path} 失败: {exc}") from exc

        if resp.status_code >= 400:
            detail = resp.text.strip()
            try:
                body = resp.json()
                detail = str(body.get("detail") or body.get("message") or detail)
            except Exception:
                pass
            raise RuntimeError(f"API {path} 返回 HTTP {resp.status_code}: {detail}")

        return resp.json()

    def resolve_account(self, requested: str | None) -> str:
        if requested and str(requested).strip():
            return str(requested).strip()
        data = self.get("/api/chat/accounts")
        default_acc = (
            data.get("default_account")
            or data.get("default_switchable_account")
            or (data.get("accounts") or [None])[0]
        )
        if not default_acc:
            raise RuntimeError("未找到可用的已解密微信账号。")
        return str(default_acc)

    def resolve_username(self, account: str, target: str, source: str | None = None) -> str:
        raw = str(target or "").strip()
        if not raw:
            raise RuntimeError("请提供会话 username（wxid / 群ID）或联系人名称。")
        if raw.startswith("wxid_") or raw.endswith("@chatroom") or raw.endswith("@openim") or raw.startswith("gh_"):
            return raw

        # Try matching against sessions first, then contacts.
        matches: list[tuple[str, str]] = []
        seen: set[str] = set()
        needle = raw.lower()

        try:
            sess_data = self.get(
                "/api/chat/sessions",
                {"account": account, "limit": 400, "include_hidden": True, "source": source},
            )
            for item in sess_data.get("sessions") or sess_data.get("items") or []:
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
            contact_data = self.get(
                "/api/chat/contacts",
                {"account": account, "keyword": raw, "source": source},
            )
            for item in contact_data.get("contacts") or contact_data.get("items") or []:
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
        # Fall back to raw value in case it is a custom WeChat ID / special system username.
        return raw


def _cmd_health(client: _ApiClient, args: argparse.Namespace) -> None:
    data = client.get("/api/health")
    if args.json:
        _print_json(data)
        return
    print(f"status={data.get('status')} service={data.get('service')} base={client.base_url}")


def _cmd_accounts(client: _ApiClient, args: argparse.Namespace) -> None:
    data = client.get("/api/chat/accounts")
    if args.json:
        _print_json(data)
        return
    infos = data.get("accountInfos") or data.get("items") or []
    if not infos:
        print("未发现已解密账号。")
        return
    for info in infos:
        acc = info.get("account") or info.get("name")
        wxid = info.get("nativeWxid") or info.get("selfUsername") or ""
        keys_ready = info.get("keysReady")
        rt = info.get("realtimeAvailable")
        src = (info.get("dataSourceStatus") or {}).get("activeSource") or info.get("defaultSource")
        print(f"{acc}  wxid={wxid}  keysReady={keys_ready}  realtime={rt}  source={src}")


def _cmd_sessions(client: _ApiClient, args: argparse.Namespace) -> None:
    account = client.resolve_account(args.account)
    data = client.get(
        "/api/chat/sessions",
        {
            "account": account,
            "limit": args.limit,
            "include_hidden": args.include_hidden,
            "include_official": args.include_official,
            "source": args.source,
        },
    )
    sessions = data.get("sessions") or data.get("items") or []
    if args.query:
        q = args.query.strip().lower()
        sessions = [
            s
            for s in sessions
            if q in str(s.get("displayName") or s.get("name") or "").lower()
            or q in str(s.get("username") or "").lower()
            or q in str(s.get("lastMessage") or "").lower()
        ]
    if args.json:
        _print_json(
            {
                "account": account,
                "count": len(sessions),
                "source": data.get("source") or (data.get("dataSourceStatus") or {}).get("activeSource"),
                "sessions": sessions,
            }
        )
        return
    for s in sessions:
        uname = s.get("username") or ""
        name = s.get("displayName") or s.get("name") or uname
        ts = _fmt_ts(s.get("lastTimestamp") or s.get("sortTimestamp"))
        unread = int(s.get("unreadCount") or 0)
        unread_tag = f" [未读:{unread}]" if unread > 0 else ""
        preview = _one_line(s.get("lastMessage") or "", 80)
        print(f"[{ts}] {name} ({uname}){unread_tag}: {preview}")


def _cmd_contacts(client: _ApiClient, args: argparse.Namespace) -> None:
    account = client.resolve_account(args.account)
    data = client.get(
        "/api/chat/contacts",
        {
            "account": account,
            "keyword": args.query,
            "source": args.source,
        },
    )
    contacts = data.get("contacts") or data.get("items") or []
    if args.limit and args.limit > 0:
        contacts = contacts[: args.limit]
    if args.json:
        _print_json({"account": account, "count": len(contacts), "contacts": contacts})
        return
    for c in contacts:
        uname = c.get("username") or ""
        display = c.get("displayName") or c.get("remark") or c.get("nickname") or uname
        nick = c.get("nickname") or ""
        remark = c.get("remark") or ""
        ctype = c.get("contactType") or c.get("type") or ""
        extra = f" (昵称:{nick})" if remark and nick and nick != remark else ""
        print(f"{display}{extra}  [{ctype}]  {uname}")


def _cmd_messages(client: _ApiClient, args: argparse.Namespace) -> None:
    account = client.resolve_account(args.account)
    username = client.resolve_username(account, args.chat, source=args.source)
    data = client.get(
        "/api/chat/messages",
        {
            "account": account,
            "username": username,
            "limit": args.limit,
            "offset": args.offset,
            "order": args.order,
            "render_types": args.render_types,
            "source": args.source,
        },
    )
    messages = data.get("messages") or data.get("items") or []
    if args.json:
        _print_json(
            {
                "account": account,
                "username": username,
                "total": data.get("total"),
                "hasMore": data.get("hasMore"),
                "count": len(messages),
                "messages": messages,
            }
        )
        return
    for m in messages:
        ts = _fmt_ts(m.get("createTime") or m.get("timestamp"))
        sender = (
            "我"
            if m.get("isSent")
            else (m.get("senderDisplayName") or m.get("senderName") or m.get("senderUsername") or username)
        )
        rtype = str(m.get("renderType") or "text")
        content = m.get("content") or m.get("text") or m.get("title") or ""
        if not content and rtype != "text":
            content = f"[{rtype}]"
        elif rtype not in {"text", ""}:
            content = f"[{rtype}] {content}"
        print(f"[{ts}] {sender}: {_one_line(content, 200)}")


def _cmd_search(client: _ApiClient, args: argparse.Namespace) -> None:
    account = client.resolve_account(args.account)
    username = (
        client.resolve_username(account, args.chat, source=args.source)
        if args.chat
        else None
    )
    data = client.get(
        "/api/chat/search",
        {
            "account": account,
            "q": args.query,
            "username": username,
            "limit": args.limit,
            "offset": args.offset,
            "start_time": args.start_time,
            "end_time": args.end_time,
            "render_types": args.render_types,
            "source": args.source,
        },
    )
    hits = data.get("hits") or data.get("messages") or data.get("items") or []
    if args.json:
        _print_json(
            {
                "account": account,
                "query": args.query,
                "username": username,
                "total": data.get("total"),
                "count": len(hits),
                "hits": hits,
            }
        )
        return
    if not hits:
        print(f"未搜索到包含 {args.query!r} 的聊天记录。")
        return
    for h in hits:
        ts = _fmt_ts(h.get("createTime") or h.get("timestamp"))
        chat_name = h.get("sessionDisplayName") or h.get("chatName") or h.get("username") or ""
        sender = "我" if h.get("isSent") else (h.get("senderDisplayName") or h.get("senderName") or "")
        content = _one_line(h.get("content") or h.get("snippet") or h.get("text") or "", 180)
        who = f"{chat_name} / {sender}" if sender and sender != chat_name else chat_name
        print(f"[{ts}] ({who}): {content}")


def _cmd_sns(client: _ApiClient, args: argparse.Namespace) -> None:
    account = client.resolve_account(args.account)
    usernames = (
        client.resolve_username(account, args.user, source=args.source)
        if args.user
        else None
    )
    data = client.get(
        "/api/sns/timeline",
        {
            "account": account,
            "limit": args.limit,
            "offset": args.offset,
            "usernames": usernames,
            "keyword": args.query,
            "source": args.source or "auto",
        },
    )
    items = data.get("timeline") or data.get("items") or data.get("posts") or []
    if args.json:
        _print_json({"account": account, "count": len(items), "timeline": items})
        return
    for post in items:
        ts = _fmt_ts(post.get("createTime") or post.get("timestamp"))
        author = post.get("displayName") or post.get("nickname") or post.get("username") or ""
        content = _one_line(post.get("contentDesc") or post.get("content") or "", 180)
        media_count = len(post.get("media") or [])
        media_tag = f" [媒体:{media_count}]" if media_count else ""
        print(f"[{ts}] {author}{media_tag}: {content}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="wechat-cli",
        description="WeChatDataAnalysis 只读命令行工具（查询本地实时/已解密微信数据）",
    )
    parser.add_argument(
        "--api-base",
        default=_default_api_base(),
        help="本地后端 API 地址（默认 http://127.0.0.1:10392，可通过 WECHAT_TOOL_API_BASE 覆盖）",
    )
    parser.add_argument(
        "--account",
        default=None,
        help="指定微信账号目录名（默认自动选择 default_account）",
    )
    parser.add_argument(
        "--source",
        choices=("auto", "realtime", "decrypted"),
        default=None,
        help="数据源模式：auto / realtime / decrypted",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="以格式化 JSON 输出结果（推荐 AI Agent 或脚本解析时使用）",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_health = sub.add_parser("health", help="检查本地后端健康状态")
    p_health.set_defaults(handler=_cmd_health)

    p_accounts = sub.add_parser("accounts", help="列出本地微信账号与实时状态")
    p_accounts.set_defaults(handler=_cmd_accounts)

    p_sessions = sub.add_parser("sessions", help="列出最近聊天会话")
    p_sessions.add_argument("--limit", type=int, default=30, help="返回条数（默认 30）")
    p_sessions.add_argument("--query", "-q", default=None, help="按名称/wxid/最后消息关键词过滤")
    p_sessions.add_argument("--include-hidden", action="store_true", help="包含隐藏会话")
    p_sessions.add_argument("--include-official", action="store_true", help="包含服务号/公众号")
    p_sessions.set_defaults(handler=_cmd_sessions)

    p_contacts = sub.add_parser("contacts", help="列出或搜索联系人与群聊")
    p_contacts.add_argument("--query", "-q", default=None, help="按备注/昵称/微信号搜索")
    p_contacts.add_argument("--limit", type=int, default=50, help="返回条数（默认 50）")
    p_contacts.set_defaults(handler=_cmd_contacts)

    p_messages = sub.add_parser("messages", help="读取指定会话的聊天记录")
    p_messages.add_argument("chat", help="会话 username（wxid / xxx@chatroom）或好友备注/群名")
    p_messages.add_argument("--limit", type=int, default=30, help="返回消息条数（默认 30，最大 500）")
    p_messages.add_argument("--offset", type=int, default=0, help="分页偏移量（默认 0）")
    p_messages.add_argument("--order", choices=("asc", "desc"), default="asc", help="排序方向（默认 asc）")
    p_messages.add_argument("--render-types", default=None, help="按消息类型筛选，逗号分隔（如 text,image）")
    p_messages.set_defaults(handler=_cmd_messages)

    p_search = sub.add_parser("search", help="搜索聊天记录")
    p_search.add_argument("query", help="搜索关键词")
    p_search.add_argument("--chat", default=None, help="限定某个会话（username 或名称）")
    p_search.add_argument("--limit", type=int, default=30, help="返回条数（默认 30）")
    p_search.add_argument("--offset", type=int, default=0, help="分页偏移量")
    p_search.add_argument("--start-time", type=int, default=None, help="起始 Unix 时间戳（秒）")
    p_search.add_argument("--end-time", type=int, default=None, help="结束 Unix 时间戳（秒）")
    p_search.add_argument("--render-types", default=None, help="消息类型筛选，逗号分隔")
    p_search.set_defaults(handler=_cmd_search)

    p_sns = sub.add_parser("sns", help="读取朋友圈时间线")
    p_sns.add_argument("--user", default=None, help="按联系人 username 或名称筛选")
    p_sns.add_argument("--query", "-q", default=None, help="按朋友圈文本关键词筛选")
    p_sns.add_argument("--limit", type=int, default=20, help="返回条数（默认 20）")
    p_sns.add_argument("--offset", type=int, default=0, help="分页偏移量")
    p_sns.set_defaults(handler=_cmd_sns)

    return parser


def main(argv: list[str] | None = None) -> int:
    # Ensure UTF-8 stdout on Windows PowerShell consoles.
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        with _ApiClient(args.api_base) as client:
            args.handler(client, args)
        return 0
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
