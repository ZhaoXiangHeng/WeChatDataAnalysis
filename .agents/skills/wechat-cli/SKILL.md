---
name: wechat-cli
description: Query local WeChat 4.x chat sessions, contacts, messages, search results, and Moments (SNS) via the hybrid read-only `wechat-cli` tool. Automatically uses a running WeChatDataAnalysis desktop/API backend if available, or falls back to standalone local SQLCipher/WAL reading. Use when the user asks to search, read, summarize, or analyze their local WeChat chat history, contacts, group chats, or Moments.
---

# WeChat Data CLI (`wechat-cli`)

Hybrid read-only CLI for local WeChat 4.x data:
- **Auto mode (default)**: Probes `http://127.0.0.1:10392/api/health` first. If WeChatDataAnalysis desktop/backend is running, uses its full API. Otherwise seamlessly falls back to standalone local SQLCipher 4.0 + incremental WAL mode.
- **Explicit override**: Pass `--mode api` or `--mode local` before the subcommand.

## First-Time Setup (Standalone Local Mode Only)

Skip this if WeChatDataAnalysis desktop app is already running. For standalone local mode without the desktop app:

```powershell
# Option A: Import from an existing WeChatDataAnalysis account_keys.json
wechat-cli init --from-keys-file "path\to\account_keys.json"

# Option B: Configure db_storage + 64-char hex database key directly
wechat-cli init --db-storage "path\to\wxid_xxx\db_storage" --key "<64-hex-key>"

# Option C: Point to an already-decrypted SQLite folder
wechat-cli init --decrypted-dir "path\to\databases\wxid_xxx"
```

## Global Options (place before subcommand)

- `--json` — output structured UTF-8 JSON (always use this when parsing as an AI agent)
- `--mode <auto|api|local>` — default `auto`
- `--account <account_name>` — override default account
- `--api-base <url>` — override backend URL (default `http://127.0.0.1:10392`)

## Commands

```powershell
# Check active mode (api vs local) and status
wechat-cli --json status

# List available accounts
wechat-cli --json accounts

# Recent sessions (optional -q filter)
wechat-cli --json sessions --limit 20
wechat-cli --json sessions -q "项目群"

# Search contacts and groups
wechat-cli --json contacts -q "张三" --limit 20

# Read messages in a chat (accepts wxid, xxx@chatroom, or remark/nickname/group name)
wechat-cli --json messages "张三" --limit 50
wechat-cli --json messages "wxid_xxx" --limit 100 --offset 50 --render-types text

# Search messages globally or within one chat
wechat-cli --json search "报销" --limit 30
wechat-cli --json search "合同" --chat "项目群" --start-time 1767225600

# Read Moments (SNS) timeline
wechat-cli --json sns --limit 20
wechat-cli --json sns --user "张三" -q "旅游"

# Voice-to-text transcription (defaults to the latest voice message in the chat)
wechat-cli --json transcribe --status
wechat-cli --json transcribe "张三"
wechat-cli --json transcribe "张三" --server-id 8318209927252299781 --force

# Daemon lifecycle & full UI-equivalent commands (API / Daemon-First mode)
wechat-cli --json daemon status
wechat-cli --json daemon start
wechat-cli --json daemon stop
wechat-cli --json keys
wechat-cli --json favorites -q "关键词" --limit 20
wechat-cli --json biz --limit 30
wechat-cli --json payments --limit 20
wechat-cli --json wrapped --meta
wechat-cli --json export "张三" --format html

# Self-update from GitHub Releases (checks or updates wechat-cli + SKILL.md)
wechat-cli --version
wechat-cli --json update --check
wechat-cli update
```

## Recommended Agent Workflow

1. Run `wechat-cli --json status` first to verify whether `api` or `local` mode is active.
2. If `local` mode reports `unconfigured`, ask the user either to start the desktop app or run `wechat-cli init`.
3. Resolve a person/group via `sessions -q "<name>"` or `contacts -q "<name>"`, then fetch context with `messages "<username>" --limit 50`.
4. Always cite timestamps and sender names when summarizing, and treat all chat data as private user information.
