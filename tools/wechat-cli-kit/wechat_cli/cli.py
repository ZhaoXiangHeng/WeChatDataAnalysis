"""Hybrid CLI entrypoint: auto-detects running desktop/API backend or runs standalone locally."""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .api_backend import ApiBackend, ApiUnavailableError
from .config import config_file, import_from_account_keys_file, upsert_account
from .daemon import daemon_start, daemon_status, daemon_stop, discover_backend_command
from .local_backend import LocalBackend
from .updater import apply_update, check_for_update, cleanup_old_binary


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
        s = value.strip()
        if not s.isdigit():
            return s
        value = int(s)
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
    return s[: max_len - 1] + "…" if len(s) > max_len else s


def _print_json(data: Any) -> None:
    sys.stdout.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _select_backend(
    mode: str,
    api_base: str,
    *,
    autostart: bool = True,
) -> ApiBackend | LocalBackend:
    if mode == "api":
        api = ApiBackend(api_base)
        if not api.is_available() and autostart and discover_backend_command() is not None:
            daemon_start(api_base)
        return api
    if mode == "local":
        return LocalBackend()
    # auto mode (Daemon-First):
    # 1) Reuse already-running desktop/daemon backend
    # 2) Auto-start local backend daemon if available
    # 3) Fall back to standalone local SQLCipher/WAL mode
    api = ApiBackend(api_base)
    if api.is_available():
        return api
    if autostart and discover_backend_command() is not None:
        try:
            daemon_start(api_base)
            return api
        except Exception:
            pass
    return LocalBackend()


def _require_api_backend(backend: ApiBackend | LocalBackend, command: str) -> ApiBackend:
    if isinstance(backend, ApiBackend):
        return backend
    raise RuntimeError(
        f"`wechat-cli {command}` 需要后台守护进程（API 模式）。"
        "请运行 `wechat-cli daemon start` 或启动桌面版。"
    )


def _cmd_init(args: argparse.Namespace) -> None:
    if args.from_keys_file:
        imported = import_from_account_keys_file(Path(args.from_keys_file))
        if not imported:
            raise RuntimeError("未从该 account_keys.json 中发现可导入的账号。")
        payload = {"status": "ok", "configFile": str(config_file()), "importedAccounts": imported}
        if args.json:
            _print_json(payload)
        else:
            print(f"已导入 {len(imported)} 个账号到 {config_file()}：{', '.join(imported)}")
        return

    if not args.db_storage and not args.decrypted_dir:
        raise RuntimeError(
            "请提供 `--db-storage <路径> --key <64位密钥>`，`--decrypted-dir <路径>`，或 `--from-keys-file <account_keys.json>`。"
        )
    account_name = str(args.account_name or "").strip()
    if not account_name:
        if args.db_storage:
            p = Path(args.db_storage).expanduser().resolve()
            account_name = p.parent.name if p.name.lower() == "db_storage" else p.name
        else:
            account_name = Path(args.decrypted_dir).expanduser().resolve().name

    saved = upsert_account(
        account_name,
        db_storage=args.db_storage or "",
        db_key=args.key or "",
        decrypted_dir=args.decrypted_dir or "",
        set_default=True,
    )
    payload = {"status": "ok", "account": account_name, "configFile": str(saved)}
    if args.json:
        _print_json(payload)
    else:
        print(f"已保存本地账号 {account_name} 到 {saved}")


def _cmd_health(backend: ApiBackend | LocalBackend, args: argparse.Namespace) -> None:
    data = backend.health()
    if args.json:
        _print_json(data)
        return
    print(f"mode={data.get('mode')} status={data.get('status')} service={data.get('service')}")


def _cmd_accounts(backend: ApiBackend | LocalBackend, args: argparse.Namespace) -> None:
    data = backend.list_accounts()
    if args.json:
        _print_json(data)
        return
    items = data.get("accounts") or []
    if not items:
        print(f"[{data.get('mode')}] 未发现可用账号。")
        return
    for info in items:
        print(
            f"[{data.get('mode')}] {info.get('account')}  wxid={info.get('wxid')}  "
            f"keysReady={info.get('keysReady')}  realtime={info.get('realtimeAvailable')}  source={info.get('source')}"
        )


def _cmd_sessions(backend: ApiBackend | LocalBackend, args: argparse.Namespace) -> None:
    account = backend.resolve_account(args.account)
    data = backend.list_sessions(
        account,
        limit=args.limit,
        query=args.query,
        include_hidden=args.include_hidden,
        include_official=args.include_official,
        source=args.source,
    )
    if args.json:
        _print_json(data)
        return
    for s in data.get("sessions") or []:
        uname = s.get("username") or ""
        name = s.get("displayName") or s.get("name") or uname
        ts = _fmt_ts(s.get("lastTimestamp") or s.get("sortTimestamp") or s.get("lastMessageTime"))
        unread = int(s.get("unreadCount") or 0)
        unread_tag = f" [未读:{unread}]" if unread > 0 else ""
        preview = _one_line(s.get("lastMessage") or "", 80)
        print(f"[{ts}] {name} ({uname}){unread_tag}: {preview}")


def _cmd_contacts(backend: ApiBackend | LocalBackend, args: argparse.Namespace) -> None:
    account = backend.resolve_account(args.account)
    data = backend.list_contacts(account, query=args.query, limit=args.limit, source=args.source)
    if args.json:
        _print_json(data)
        return
    for c in data.get("contacts") or []:
        uname = c.get("username") or ""
        display = c.get("displayName") or c.get("remark") or c.get("nickname") or uname
        nick = c.get("nickname") or ""
        remark = c.get("remark") or ""
        ctype = c.get("contactType") or c.get("type") or ""
        extra = f" (昵称:{nick})" if remark and nick and nick != remark else ""
        print(f"{display}{extra}  [{ctype}]  {uname}")


def _cmd_messages(backend: ApiBackend | LocalBackend, args: argparse.Namespace) -> None:
    account = backend.resolve_account(args.account)
    data = backend.list_messages(
        account,
        args.chat,
        limit=args.limit,
        offset=args.offset,
        order=args.order,
        render_types=args.render_types,
        source=args.source,
    )
    if args.json:
        _print_json(data)
        return
    for m in data.get("messages") or []:
        ts = _fmt_ts(m.get("createTime") or m.get("timestamp"))
        sender = (
            "我"
            if m.get("isSent")
            else (m.get("senderDisplayName") or m.get("senderName") or m.get("senderUsername") or data.get("username"))
        )
        rtype = str(m.get("renderType") or "text")
        content = m.get("content") or m.get("text") or m.get("title") or ""
        transcript = str(m.get("voiceTranscript") or "").strip()
        if rtype == "voice" and transcript:
            content = f"[voice] {transcript}"
        elif not content and rtype != "text":
            content = f"[{rtype}]"
        elif rtype not in {"text", ""}:
            content = f"[{rtype}] {content}"
        print(f"[{ts}] {sender}: {_one_line(content, 200)}")


def _cmd_search(backend: ApiBackend | LocalBackend, args: argparse.Namespace) -> None:
    account = backend.resolve_account(args.account)
    data = backend.search_messages(
        account,
        args.query,
        chat=args.chat,
        limit=args.limit,
        offset=args.offset,
        start_time=args.start_time,
        end_time=args.end_time,
        render_types=args.render_types,
        source=args.source,
    )
    if args.json:
        _print_json(data)
        return
    hits = data.get("hits") or []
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


def _cmd_sns(backend: ApiBackend | LocalBackend, args: argparse.Namespace) -> None:
    account = backend.resolve_account(args.account)
    data = backend.list_sns(
        account,
        user=args.user,
        query=args.query,
        limit=args.limit,
        offset=args.offset,
        source=args.source,
    )
    if args.json:
        _print_json(data)
        return
    for post in data.get("timeline") or []:
        ts = _fmt_ts(post.get("createTime") or post.get("timestamp"))
        author = post.get("displayName") or post.get("nickname") or post.get("username") or ""
        content = _one_line(post.get("contentDesc") or post.get("content") or "", 180)
        media_count = len(post.get("media") or [])
        media_tag = f" [媒体:{media_count}]" if media_count else ""
        print(f"[{ts}] {author}{media_tag}: {content}")


def _cmd_transcribe(backend: ApiBackend | LocalBackend, args: argparse.Namespace) -> None:
    if args.status:
        data = backend.voice_status()
        if args.json:
            _print_json(data)
            return
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    if not args.chat:
        raise RuntimeError("请提供会话名称/username（或加 `--status` 查看语音转文字引擎状态）。")
    account = backend.resolve_account(args.account)
    data = backend.transcribe_voice(
        account,
        args.chat,
        server_id=args.server_id,
        force=args.force,
        source=args.source,
    )
    if args.json:
        _print_json(data)
        return
    res = data.get("result") or {}
    text = res.get("text") or res.get("transcript") or ""
    ts = _fmt_ts(data.get("createTime"))
    print(f"[{ts}] serverId={data.get('serverId')} ({data.get('mode')}): {text}")


def _cmd_daemon(args: argparse.Namespace) -> None:
    action = args.action
    if action == "status":
        data = daemon_status(args.api_base)
    elif action == "start":
        data = daemon_start(args.api_base, wait_seconds=args.wait)
    elif action == "stop":
        data = daemon_stop()
    else:
        raise RuntimeError(f"Unknown daemon action: {action}")
    if args.json:
        _print_json(data)
        return
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _cmd_update(args: argparse.Namespace) -> None:
    data = check_for_update() if args.check else apply_update(force=args.force)
    if args.json:
        _print_json(data)
        return
    if args.check:
        if data.get("hasUpdate"):
            print(
                f"发现新版本：{data['currentVersion']} -> {data['latestVersion']}\n"
                f"运行 `wechat-cli update` 即可自动更新（{data.get('releaseUrl')}）"
            )
        else:
            print(f"当前已是最新版本：{data['currentVersion']}（远端：{data['latestVersion']}）")
        return
    if data.get("status") == "up_to_date":
        print(f"当前已是最新版本：{data['currentVersion']}（如需强制重装可加 --force）")
    else:
        print(
            f"已更新到 {data.get('latestVersion')}（方式：{data.get('method')}）"
            + (f"\n已同步 Skill：{data.get('skillPath')}" if data.get("skillPath") else "")
        )


def _cmd_keys(backend: ApiBackend | LocalBackend, args: argparse.Namespace) -> None:
    api = _require_api_backend(backend, "keys")
    account = api.resolve_account(args.account)
    data = api.get_keys(account)
    kobj = data.get("keys") if isinstance(data.get("keys"), dict) else data
    # Redact secret key values in human-readable output; keep status flags clear.
    safe = {
        "mode": data.get("mode"),
        "account": account,
        "dbKeyPresent": bool(kobj.get("db_key") or kobj.get("dbKeyPresent")),
        "imageXorKeyPresent": bool(kobj.get("image_xor_key") or kobj.get("imageXorKeyPresent")),
        "imageAesKeyPresent": bool(kobj.get("image_aes_key") or kobj.get("imageAesKeyPresent")),
        "updatedAt": kobj.get("updated_at") or kobj.get("updatedAt") or "",
    }
    if args.json:
        _print_json(safe)
        return
    print(
        f"account={safe['account']} dbKey={safe['dbKeyPresent']} "
        f"imageXor={safe['imageXorKeyPresent']} imageAes={safe['imageAesKeyPresent']} "
        f"updatedAt={safe['updatedAt']}"
    )


def _cmd_favorites(backend: ApiBackend | LocalBackend, args: argparse.Namespace) -> None:
    api = _require_api_backend(backend, "favorites")
    account = api.resolve_account(args.account)
    data = api.list_favorites(
        account,
        query=args.query or "",
        kind=args.kind,
        limit=args.limit,
        offset=args.offset,
        source=args.source,
    )
    if args.json:
        _print_json(data)
        return
    for item in data.get("items") or []:
        ts = _fmt_ts(item.get("updateTime") or item.get("createTime") or item.get("timestamp"))
        kind = item.get("kind") or item.get("type") or ""
        title = _one_line(item.get("title") or item.get("summary") or item.get("content") or "", 120)
        print(f"[{ts}] [{kind}] {title}")


def _cmd_biz(backend: ApiBackend | LocalBackend, args: argparse.Namespace) -> None:
    api = _require_api_backend(backend, "biz")
    account = api.resolve_account(args.account)
    data = api.list_biz(account, source=args.source)
    items = data.get("items") or []
    if args.limit > 0:
        items = items[: args.limit]
        data["items"] = items
        data["count"] = len(items)
    if args.json:
        _print_json(data)
        return
    for b in items:
        uname = b.get("username") or ""
        name = b.get("displayName") or b.get("nickname") or b.get("name") or uname
        ts = _fmt_ts(b.get("latestTime") or b.get("lastTimestamp"))
        print(f"[{ts}] {name} ({uname})")


def _cmd_payments(backend: ApiBackend | LocalBackend, args: argparse.Namespace) -> None:
    api = _require_api_backend(backend, "payments")
    account = api.resolve_account(args.account)
    data = api.list_payments(account, limit=args.limit, offset=args.offset, source=args.source)
    if args.json:
        _print_json(data)
        return
    for r in data.get("records") or []:
        ts = _fmt_ts(r.get("createTime") or r.get("timestamp"))
        title = _one_line(r.get("title") or r.get("summary") or r.get("content") or "", 120)
        amount = r.get("amount") or r.get("fee") or ""
        amt_tag = f" ({amount})" if amount else ""
        print(f"[{ts}]{amt_tag} {title}")


def _cmd_wrapped(backend: ApiBackend | LocalBackend, args: argparse.Namespace) -> None:
    api = _require_api_backend(backend, "wrapped")
    account = api.resolve_account(args.account)
    data = api.get_wrapped(account, year=args.year, meta_only=args.meta, refresh=args.refresh)
    if args.json:
        _print_json(data)
        return
    print(f"account={account} year={data.get('year')} cards={len(data.get('cards') or [])}")
    for c in (data.get("cards") or [])[:15]:
        cid = c.get("id") if isinstance(c, dict) else c
        title = c.get("title", "") if isinstance(c, dict) else ""
        print(f"  - {cid}: {title}")


def _cmd_export(backend: ApiBackend | LocalBackend, args: argparse.Namespace) -> None:
    api = _require_api_backend(backend, "export")
    account = api.resolve_account(args.account)
    data = api.export_chat(
        account,
        args.chat,
        fmt=args.format,
        output_dir=args.output_dir or "",
        source=args.source,
    )
    if args.json:
        _print_json(data)
        return
    print(json.dumps(data, ensure_ascii=False, indent=2))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="wechat-cli",
        description="双模式本地微信只读 CLI（自动检测桌面版 API，未启动时自动切换独立本地直连模式）",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"wechat-cli {__version__}",
    )
    parser.add_argument(
        "--mode",
        choices=("auto", "api", "local"),
        default=os.environ.get("WECHAT_CLI_MODE", "auto"),
        help="运行模式：auto（默认，优先桌面版 API，离线自动降级本地直连）/ api / local",
    )
    parser.add_argument(
        "--api-base",
        default=_default_api_base(),
        help="桌面版后端 API 地址（默认 http://127.0.0.1:10392）",
    )
    parser.add_argument("--account", default=None, help="指定账号目录名（默认自动选择）")
    parser.add_argument(
        "--source",
        choices=("auto", "realtime", "decrypted"),
        default=None,
        help="API 模式下的数据源选择",
    )
    parser.add_argument(
        "--no-autostart",
        action="store_true",
        help="禁止在后端未运行时自动拉起本地守护进程",
    )
    parser.add_argument("--json", action="store_true", help="输出结构化 JSON（推荐 AI Agent/脚本使用）")

    sub = parser.add_subparsers(dest="command", required=True)

    p_daemon = sub.add_parser("daemon", help="管理共享后台守护进程（start / stop / status）")
    p_daemon.add_argument("action", choices=("start", "stop", "status"))
    p_daemon.add_argument("--wait", type=float, default=25.0, help="start 等待就绪秒数（默认 25）")

    p_update = sub.add_parser("update", help="从 GitHub Releases 检查或自更新 wechat-cli 与 Skill")
    p_update.add_argument("--check", action="store_true", help="仅检查是否有新版本，不执行更新")
    p_update.add_argument("--force", action="store_true", help="即使当前已是最新版本也强制重新下载覆盖")

    p_init = sub.add_parser("init", help="配置独立本地模式（db_storage + 密钥，或导入 account_keys.json）")
    p_init.add_argument("--account-name", default=None, help="自定义账号名称")
    p_init.add_argument("--db-storage", default=None, help="微信 4.x db_storage 目录路径")
    p_init.add_argument("--key", default=None, help="64 位十六进制数据库密钥")
    p_init.add_argument("--decrypted-dir", default=None, help="已解密 SQLite 目录路径（可选）")
    p_init.add_argument("--from-keys-file", default=None, help="从 WeChatDataAnalysis 的 account_keys.json 一键导入")

    sub.add_parser("health", help="检查当前生效模式与运行状态").set_defaults(handler=_cmd_health)
    sub.add_parser("status", help="health 的别名").set_defaults(handler=_cmd_health)
    sub.add_parser("accounts", help="列出可用微信账号").set_defaults(handler=_cmd_accounts)

    p_sessions = sub.add_parser("sessions", help="列出最近聊天会话")
    p_sessions.add_argument("--limit", type=int, default=30)
    p_sessions.add_argument("--query", "-q", default=None)
    p_sessions.add_argument("--include-hidden", action="store_true")
    p_sessions.add_argument("--include-official", action="store_true")
    p_sessions.set_defaults(handler=_cmd_sessions)

    p_contacts = sub.add_parser("contacts", help="列出或搜索联系人与群聊")
    p_contacts.add_argument("--query", "-q", default=None)
    p_contacts.add_argument("--limit", type=int, default=50)
    p_contacts.set_defaults(handler=_cmd_contacts)

    p_messages = sub.add_parser("messages", help="读取指定会话的聊天记录")
    p_messages.add_argument("chat", help="username（wxid / 群ID）或备注/群名")
    p_messages.add_argument("--limit", type=int, default=30)
    p_messages.add_argument("--offset", type=int, default=0)
    p_messages.add_argument("--order", choices=("asc", "desc"), default="asc")
    p_messages.add_argument("--render-types", default=None)
    p_messages.set_defaults(handler=_cmd_messages)

    p_search = sub.add_parser("search", help="搜索聊天记录")
    p_search.add_argument("query", help="搜索关键词")
    p_search.add_argument("--chat", default=None)
    p_search.add_argument("--limit", type=int, default=30)
    p_search.add_argument("--offset", type=int, default=0)
    p_search.add_argument("--start-time", type=int, default=None)
    p_search.add_argument("--end-time", type=int, default=None)
    p_search.add_argument("--render-types", default=None)
    p_search.set_defaults(handler=_cmd_search)

    p_sns = sub.add_parser("sns", help="读取朋友圈时间线")
    p_sns.add_argument("--user", default=None)
    p_sns.add_argument("--query", "-q", default=None)
    p_sns.add_argument("--limit", type=int, default=20)
    p_sns.add_argument("--offset", type=int, default=0)
    p_sns.set_defaults(handler=_cmd_sns)

    p_transcribe = sub.add_parser("transcribe", help="将语音消息转为中文文字（默认转写该会话最新一条语音）")
    p_transcribe.add_argument("chat", nargs="?", default=None, help="会话 username（wxid / 群ID）或备注/群名")
    p_transcribe.add_argument("--server-id", type=int, default=None, help="指定语音消息的 serverId（省略则自动取最新一条语音）")
    p_transcribe.add_argument("--force", action="store_true", help="忽略已有缓存强制重新识别")
    p_transcribe.add_argument("--status", action="store_true", help="查看本地语音转文字引擎与模型状态")
    p_transcribe.set_defaults(handler=_cmd_transcribe)

    sub.add_parser("keys", help="查看当前账号密钥状态（已脱敏，不输出明文密钥）").set_defaults(handler=_cmd_keys)

    p_fav = sub.add_parser("favorites", help="列出或搜索微信收藏")
    p_fav.add_argument("--query", "-q", default=None)
    p_fav.add_argument("--kind", default="all")
    p_fav.add_argument("--limit", type=int, default=30)
    p_fav.add_argument("--offset", type=int, default=0)
    p_fav.set_defaults(handler=_cmd_favorites)

    p_biz = sub.add_parser("biz", help="列出服务号/公众号")
    p_biz.add_argument("--limit", type=int, default=50)
    p_biz.set_defaults(handler=_cmd_biz)

    p_pay = sub.add_parser("payments", help="查看微信支付记录")
    p_pay.add_argument("--limit", type=int, default=30)
    p_pay.add_argument("--offset", type=int, default=0)
    p_pay.set_defaults(handler=_cmd_payments)

    p_wrapped = sub.add_parser("wrapped", help="获取年度总结统计数据")
    p_wrapped.add_argument("--year", type=int, default=None, help="年份（如 2026）")
    p_wrapped.add_argument("--meta", action="store_true", help="仅获取轻量目录元信息")
    p_wrapped.add_argument("--refresh", action="store_true", help="忽略缓存强制重新计算")
    p_wrapped.set_defaults(handler=_cmd_wrapped)

    p_export = sub.add_parser("export", help="发起指定会话聊天记录导出任务")
    p_export.add_argument("chat", help="会话 username 或备注/群名")
    p_export.add_argument("--format", choices=("html", "json", "txt", "xlsx"), default="html")
    p_export.add_argument("--output-dir", default=None, help="导出目标目录（可选）")
    p_export.set_defaults(handler=_cmd_export)

    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    cleanup_old_binary()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            _cmd_init(args)
            return 0
        if args.command == "daemon":
            _cmd_daemon(args)
            return 0
        if args.command == "update":
            _cmd_update(args)
            return 0
        backend = _select_backend(args.mode, args.api_base, autostart=not args.no_autostart)
        args.handler(backend, args)
        return 0
    except (RuntimeError, ApiUnavailableError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
