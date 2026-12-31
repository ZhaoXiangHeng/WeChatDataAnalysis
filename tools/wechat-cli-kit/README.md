# wechat-cli-kit（双模式微信只读 CLI + Agent Skill）

一个可独立分发、开箱即用的本地微信 4.x 只读命令行工具，并附带 AI Agent Skill：

- **自动双模式切换（`--mode auto`，默认）**：
  - 检测到本机运行着 WeChatDataAnalysis 桌面版/后端（`http://127.0.0.1:10392`）→ 自动走 **API 模式**（完整富消息渲染、FTS 全文搜索、朋友圈等）。
  - 未安装或未启动桌面版 → 自动切换 **独立本地直连模式**（内置纯 Python SQLCipher 4.0 解密 + 增量 WAL 补丁，直接查询本地微信数据库）。

## 1. 一键安装（发给同学后执行）

在 PowerShell 中进入本目录运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

脚本会自动完成两件事：
1. 安装 `wechat-cli` 命令（如果存在 `dist\wechat-cli.exe` 则直接免 Python 安装；否则自动用 `uv tool install` 或 `pip install --user`）。
2. 将 `skills\wechat-cli\SKILL.md` 安装到 `~/.agents/skills/wechat-cli/`，供 AI Agent 自动发现。

## 2. 使用方式

### 情况 A：本机已启动 WeChatDataAnalysis 桌面版
无需任何配置，直接执行：

```powershell
wechat-cli status
wechat-cli sessions --limit 10
wechat-cli messages "张三" --limit 30
```

### 情况 B：未装/未启桌面版（完全独立本地模式）
首次执行一次 `init` 保存本地路径与密钥（仅保存在本机 `%USERPROFILE%\.wechat-cli\config.json`）：

```powershell
# 方式 1：从已有的 account_keys.json 一键导入
wechat-cli init --from-keys-file "E:\data\weixin-export\account_keys.json"

# 方式 2：手动指定 db_storage 和 64 位十六进制密钥
wechat-cli init --db-storage "D:\WeChatFiles\wxid_xxx\db_storage" --key "<64位十六进制密钥>"

# 方式 3：直接指向已解密的 SQLite 目录（无需密钥）
wechat-cli init --decrypted-dir "E:\data\weixin-export\databases\wxid_xxx"
```

之后直接运行全部命令，支持 `--json` 供脚本或 AI Agent 解析：

```powershell
wechat-cli --json status
wechat-cli --json sessions --limit 20
wechat-cli --json contacts -q "张三"
wechat-cli --json messages "张三" --limit 50
wechat-cli --json search "关键词" --limit 20
wechat-cli --json sns --limit 10
wechat-cli --json transcribe --status
wechat-cli --json transcribe "张三"
wechat-cli update --check
wechat-cli update
```

> 如需在**不启动桌面版**的独立本地模式下使用语音转文字，可安装可选依赖：`uv tool install --force --with pilk --with faster-whisper .`（或 `pip install ".[voice]"`）。

## 3. 打包成免 Python 单文件 `.exe`（可选）

如果你想发给没装 Python 的同学，先在本机运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\build-exe.ps1
```

生成 `dist\wechat-cli.exe` 后，把整个 `wechat-cli-kit` 压缩发给同学运行 `install.ps1` 即可。
