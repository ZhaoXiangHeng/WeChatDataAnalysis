---
name: wechat-cli
description: Query and analyze local WeChat 4.x data (sessions, contacts, messages, full-text search, Moments, voice-to-text, favorites, payments, official accounts, annual wrapped, and exports) via `wechat-cli`. Automatically connects to the shared local WeChatDataAnalysis daemon or starts it on demand. Use when the user asks to search, read, transcribe, summarize, or export their local WeChat history.
---

# WeChat Data CLI (`wechat-cli`)

Zero-dependency read-only CLI backed by the shared local WeChatDataAnalysis daemon (`http://127.0.0.1:10392`).
- If the desktop app or daemon is already running, commands talk to it directly.
- If not running, `wechat-cli` automatically starts the bundled `wechat-backend.exe` in the background (pass `--no-autostart` to disable).

## Global Options (place before subcommand)

- `--json` — output structured UTF-8 JSON (always use this when parsing as an AI agent)
- `--account <account_name>` — override default account
- `--source <auto|realtime|decrypted>` — override data source mode
- `--api-base <url>` — override daemon URL (default `http://127.0.0.1:10392`)
- `--version` — show CLI version

## Commands

```powershell
# Daemon & account status
wechat-cli --json status
wechat-cli --json daemon status     # start | stop | status
wechat-cli --json accounts
wechat-cli --json keys

# Sessions, contacts, messages & full-text search
wechat-cli --json sessions --limit 20
wechat-cli --json sessions -q "项目群"
wechat-cli --json contacts -q "张三" --limit 20
wechat-cli --json messages "张三" --limit 50
wechat-cli --json messages "wxid_xxx" --limit 100 --offset 50 --render-types text
wechat-cli --json search "报销" --limit 30
wechat-cli --json search "合同" --chat "项目群" --start-time 1767225600

# Moments (SNS) & voice-to-text transcription
wechat-cli --json sns --limit 20
wechat-cli --json sns --user "张三" -q "旅游"
wechat-cli --json transcribe --status
wechat-cli --json transcribe "张三"

# Full UI-equivalent features
wechat-cli --json favorites -q "关键词" --limit 20
wechat-cli --json biz --limit 30
wechat-cli --json payments --limit 20
wechat-cli --json wrapped --meta
wechat-cli --json export "张三" --format html

# Self-update CLI + Skill, or upgrade from CLI-only to the full Desktop UI app
wechat-cli --json update --check
wechat-cli update
wechat-cli install-desktop --cleanup
```

## Recommended Agent Workflow

1. Run `wechat-cli --json status` (or `accounts`) first; it will auto-start the local daemon if installed.
2. To look up a specific person or group, run `sessions -q "<name>"` or `contacts -q "<name>"` first, then `messages "<username>" --limit 50`.
3. For topic-based questions across chats, run `search "<keyword>" --limit 30`, then fetch surrounding messages if needed.
4. Always cite timestamps and sender names when summarizing, and treat all chat contents as private user data.
