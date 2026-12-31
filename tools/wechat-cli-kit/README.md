# wechat-cli-kit（无界面完整 CLI 套件 + Agent Skill）

内含单文件 `wechat-cli.exe`、完整后台守护进程 `wechat-backend.exe`、一键安装脚本与通用 AI Agent Skill。无需 Python / Node.js / Electron 即可在本地使用完整功能。

## 一键安装

在 PowerShell 中进入解压目录运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

脚本会自动：
1. 将 `wechat-cli.exe` 与 `wechat-backend.exe` 安装到 `%LOCALAPPDATA%\wechat-cli\bin` 并加入用户 `PATH`；
2. 将 `skills\wechat-cli\SKILL.md` 安装到 `~/.agents/skills/wechat-cli/SKILL.md`。

## 常用命令（支持 `--json`）

```powershell
wechat-cli status
wechat-cli daemon status          # start / stop / status
wechat-cli accounts
wechat-cli keys
wechat-cli sessions --limit 20
wechat-cli contacts -q "张三"
wechat-cli messages "张三" --limit 50
wechat-cli search "关键词" --limit 30
wechat-cli sns --limit 20
wechat-cli transcribe "张三"
wechat-cli favorites --limit 20
wechat-cli biz --limit 30
wechat-cli payments --limit 20
wechat-cli wrapped --meta
wechat-cli export "张三" --format html
wechat-cli update --check         # 检查更新
wechat-cli update                 # 一键更新 CLI、后台与 Skill
```
