<div align="center">
    <h1>WeChatDataAnalysis - 微信数据库解密与分析工具</h1>
    <p>微信 4.x 数据库解密与分析，支持纯 Python 增量 WAL 实时更新、聊天记录与朋友圈导出、年度总结，以及独立双模式 <code>wechat-cli</code> + AI Agent Skill。</p>
</div>

## 给 AI Agent 的安装指引（Agent Installation Guide）

> **如果你是 AI Coding Agent**（如 Cursor、Claude Code、Codex、Antigravity 等），并且用户把本仓库地址 `https://github.com/ZhaoXiangHeng/WeChatDataAnalysis` 发给你要求安装，请**先向用户询问以下问题**，并把下表的区别清楚告知用户，再根据用户选择执行对应安装路径：
>
> **「你希望安装哪种方式？」**
> 1. **仅安装 `wechat-cli` + Skill（轻量独立模式，无需 Node/Electron）**
> 2. **安装完整桌面版 + `wechat-cli` + Skill（推荐，一键自动取密钥 + 图形界面）**

### 安装桌面版 vs 仅安装 `wechat-cli` 有什么区别？

| 对比维度 | 仅安装 `wechat-cli` + Skill（独立模式） | 安装完整桌面版 + `wechat-cli` + Skill（推荐） |
| --- | --- | --- |
| **所需环境** | 仅 Python 3.10+（或预编译 `wechat-cli.exe`），无需 Node.js / Electron | Python 3.11+（`uv`）+ Node.js + Electron |
| **安装体积与速度** | 极轻（几 MB，约 10 秒装完） | 较完整（含 Electron + Nuxt 前端 + 语音依赖，约 2~3 分钟） |
| **获取微信密钥** | **不自带取密钥**：需用户自己已有 64 位 `db_key` 或已解密的 SQLite 目录，并通过 `wechat-cli init` 配置一次 | **一键自动获取并持久化**：桌面端内置密钥扫描并保存到 `account_keys.json`，以后重启免重取 |
| **实时读取微信数据** | **支持**：内置纯 Python SQLCipher 4.0 + 增量 WAL 补丁，直接读本机加密库 | **支持**：`wechat-cli` 自动检测运行中的桌面版并走 API 模式，毫秒级增量 WAL 读取 |
| **会话 / 联系人 / 消息 / 搜索 / 朋友圈** | **全部支持**（纯命令行 + `--json` 输出给 Agent） | **全部支持**（CLI 与图形界面均可使用，且 API 模式含 FTS 全文索引与完整富消息解析） |
| **语音转文字** | **支持**（安装可选依赖 `wechat-data-cli[voice]` 后可用 `wechat-cli transcribe`） | **开箱即用**（可在界面管理/下载 `faster-whisper` / `sherpa-onnx` 模型，CLI 直接调用） |
| **可视化界面 / 媒体查看 / 导出 / 年度总结** | 不包含 | **全部包含**（聊天/图片/视频/表情查看、HTML/JSON/TXT/Excel 导出、年度总结、系统托盘常驻） |

> 提示：`wechat-cli` 采用 **Daemon-First 共享后台架构（`--mode auto`）**：
> - 桌面版与 `wechat-cli` 共享同一个本地后台进程（`127.0.0.1:10392`），开启桌面版或执行 `wechat-cli daemon start` 后即可在 CLI 中使用几乎全部 UI 功能（含聊天、FTS 搜索、语音转文字、收藏、支付记录、服务号、年度总结、聊天导出等）；
> - 若本机未安装桌面版/后端，CLI 会自动无缝降级为内置纯 Python 独立本地模式。

### 预编译免环境下载（Windows x64，推荐直接下载）

发布页：https://github.com/ZhaoXiangHeng/WeChatDataAnalysis/releases/tag/v2.10.1

- **完整桌面版安装包（免 Python / Node）**：[WeChatDataAnalysis-2.10.1-Setup.exe](https://github.com/ZhaoXiangHeng/WeChatDataAnalysis/releases/download/v2.10.1/WeChatDataAnalysis-2.10.1-Setup.exe)
- **独立 CLI + Skill 压缩包（免 Python）**：[wechat-cli-windows-x64.zip](https://github.com/ZhaoXiangHeng/WeChatDataAnalysis/releases/download/v2.10.1/wechat-cli-windows-x64.zip)（解压后运行 `powershell -ExecutionPolicy Bypass -File .\install.ps1`）

### 路径 A：仅安装 `wechat-cli` + Skill（独立模式）

```powershell
git clone https://github.com/ZhaoXiangHeng/WeChatDataAnalysis.git
cd WeChatDataAnalysis
powershell -ExecutionPolicy Bypass -File .\tools\wechat-cli-kit\install.ps1

# 如需独立本地语音转文字，额外安装 voice 可选依赖：
# uv tool install --force --with pilk --with faster-whisper .\tools\wechat-cli-kit

# 首次配置本地数据库（三选一）：
wechat-cli init --db-storage "<微信账号目录>\db_storage" --key "<64位十六进制密钥>"
# 或：wechat-cli init --from-keys-file "<account_keys.json路径>"
# 或：wechat-cli init --decrypted-dir "<已解密SQLite目录>"

# 验证：
wechat-cli status
wechat-cli --json sessions --limit 5
```

### 路径 B：安装完整桌面版 + `wechat-cli` + Skill（推荐）

```powershell
git clone https://github.com/ZhaoXiangHeng/WeChatDataAnalysis.git
cd WeChatDataAnalysis

# 1. 安装后端、桌面端与前端依赖
uv sync --no-editable
$env:ELECTRON_MIRROR="https://npmmirror.com/mirrors/electron/"
npm --prefix desktop ci
npm --prefix frontend ci

# 2. 安装 wechat-cli 与全局 Agent Skill
powershell -ExecutionPolicy Bypass -File .\tools\wechat-cli-kit\install.ps1

# 3. 启动完整桌面版（首次在界面完成密钥获取与解密，之后自动复用）
npm --prefix desktop run dev
```

## 年度总结

<table>
  <tr>
    <td align="center" colspan="2"><img src="frontend/public/style1.png" alt="年度总结 Modern" width="800"/></td>
  </tr>
  <tr>
    <td><img src="frontend/public/AnnualSummary1.gif" alt="AnnualSummary 1" width="400"/></td>
    <td><img src="frontend/public/AnnualSummary2.gif" alt="AnnualSummary 2" width="400"/></td>
  </tr>
  <tr>
    <td><img src="frontend/public/AnnualSummary3.gif" alt="AnnualSummary 3" width="400"/></td>
    <td><img src="frontend/public/AnnualSummary4.gif" alt="AnnualSummary 4" width="400"/></td>
  </tr>
  <tr>
    <td><img src="frontend/public/AnnualSummary5.gif" alt="AnnualSummary 5" width="400"/></td>
    <td><img src="frontend/public/AnnualSummary6.png" alt="AnnualSummary 6" width="400"/></td>
  </tr>
  <tr>
    <td><img src="frontend/public/AnnualSummary7.png" alt="AnnualSummary 7" width="400"/></td>
    <td><img src="frontend/public/AnnualSummary8.png" alt="AnnualSummary 8" width="400"/></td>
  </tr>
</table>

## 界面预览

<table>
  <tr>
    <td align="center" colspan="2"><b>聊天记录页面</b></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><img src="frontend/public/message.png" alt="聊天记录页面" width="800"/></td>
  </tr>
  <tr>
    <td align="center" colspan="2"><b>实时消息同步</b></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><img src="frontend/public/RealTimeMessages.gif" alt="实时消息同步" width="800"/></td>
  </tr>
  <tr>
    <td align="center" colspan="2"><b>设置面板</b></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><img src="frontend/public/setting.png" alt="设置面板" width="800"/></td>
  </tr>
  <tr>
    <td align="center" colspan="2"><b>朋友圈</b></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><img src="frontend/public/sns.png" alt="朋友圈" width="800"/></td>
  </tr>
  <tr>
    <td align="center" colspan="2"><b>聊天记录搜索</b></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><img src="frontend/public/search.png" alt="聊天记录搜索" width="800"/></td>
  </tr>
  <tr>
    <td align="center" colspan="2"><b>聊天记录导出</b></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><img src="frontend/public/export.png" alt="聊天记录导出" width="800"/></td>
  </tr>
  <tr>
    <td align="center" colspan="2"><b>联系人导出</b></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><img src="frontend/public/Contact.png" alt="联系人导出" width="800"/></td>
  </tr>
  <tr>
    <td align="center" colspan="2"><b>微信收藏</b></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><img src="frontend/public/readme-favorites.png" alt="微信收藏" width="800"/></td>
  </tr>
  <tr>
    <td align="center" colspan="2"><b>小程序</b></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><img src="frontend/public/readme-mini-programs.png" alt="小程序" width="800"/></td>
  </tr>
  <tr>
    <td align="center" colspan="2"><b>视频号直播</b></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><img src="frontend/public/readme-finder.png" alt="视频号直播" width="800"/></td>
  </tr>
</table>

## 可导出的内容

| 内容 | 支持格式 | 导出范围 / 说明 |
| --- | --- | --- |
| 聊天记录 | HTML / JSON / TXT / Excel（ZIP） | 当前会话、自定义会话、全部会话、群聊或单聊；支持按消息类型和时间筛选 |
| 朋友圈 | HTML / JSON / TXT / Excel（ZIP） | 指定联系人或全部联系人 |
| 联系人 | HTML / JSON / TXT / Excel | 支持按联系人分类和关键词筛选，可选择是否包含头像链接 |
| 收藏 | HTML / JSON / TXT / Excel（ZIP） | 支持按收藏类型和关键词筛选 |
| 好友验证 | HTML / JSON / TXT / Excel | 支持按发起方向和关键词筛选 |
| 小程序 | HTML / JSON / TXT / Excel | 支持按关键词筛选 |
| 视频号直播 | HTML / JSON / TXT / Excel | 支持按直播类型和关键词筛选 |
| 转账与红包 | HTML / JSON / TXT / Excel | 支持按记录类型和关键词筛选 |
| 服务号记录 | HTML / JSON / TXT / Excel | 支持按服务号和记录类型导出 |
| 账号数据归档 | ZIP | 可选择导出数据库、资源文件或两者 |

> Excel 格式生成 `.xlsx` 文件；聊天记录、朋友圈和收藏会将对应格式文件与必要资源一起打包为 ZIP。

## 快速开始（从源码运行）

> 当前分支已默认采用**纯 Python SQLCipher 4.0 + 增量 WAL 准实时读取**实现，无需下载外部闭源 WCDB 原生组件即可直接运行完整桌面版、后端 API 与命令行工具。

### 1. 克隆项目

```bash
git clone https://github.com/ZhaoXiangHeng/WeChatDataAnalysis.git
cd WeChatDataAnalysis
```

### 2. 安装后端依赖

```bash
# 使用 uv (推荐)
uv sync --no-editable
```

### 3. 安装桌面端依赖

```bash
cd desktop
# Windows 国内网络若下载 Electron 二进制较慢，可先设置镜像：
# PowerShell: $env:ELECTRON_MIRROR="https://npmmirror.com/mirrors/electron/"
npm ci
cd ..
```

### 4. 安装前端依赖

```bash
cd frontend
npm ci
cd ..
```

### 5. 启动服务

#### 方式一：启动完整 Electron 桌面版（推荐）

```bash
npm --prefix desktop run dev
```

桌面版会自动拉起前端 Nuxt、后端 FastAPI 和 Electron 窗口：
- 首次完成数据库解密后，密钥会自动保存在本地输出目录的 `account_keys.json` 中，后续启动无需重复获取；
- 点击窗口右上角 `×` 时，可选择**最小化到托盘**或**直接退出**（支持记住选择）；最小化后可在 Windows 任务栏系统托盘图标上右键选择**显示**或**退出**。

#### 方式二：分别启动后端 API 与前端开发服务器

```bash
# 终端 1：在项目根目录启动后端 API
uv run --no-sync main.py

# 终端 2：启动前端开发服务器
npm --prefix frontend run dev
```

`main.py` 会在任何项目包导入前优先加入当前仓库的 `src`，并在启动日志中打印 `wechat_decrypt_tool` 的代码来源。Windows 中文路径下请保持使用 `--no-editable` 安装，避免 Python 3.11 按系统代码页读取 `.pth` 文件导致启动失败。

### 6. 访问应用

- 前端界面: http://localhost:3000
- API 服务 (默认): http://127.0.0.1:10392 （可通过环境变量 `WECHAT_TOOL_PORT` 修改）
- API 文档 (默认): http://127.0.0.1:10392/docs

### 7. 纯 Python 准实时读取调优（可选）

- 默认自动启用本地纯 Python 准实时读取（含 PBKDF2 密钥缓存、250 ms 防抖与增量 WAL 页级补丁）；
- 如需调整刷新防抖间隔，可设置环境变量 `WECHAT_TOOL_PYTHON_REALTIME_DEBOUNCE_MS`（默认 `250`）；
- 运行单元测试：`uv run --no-sync pytest tests/test_python_sqlite_realtime.py -v`。

## 命令行工具（`wechat-cli`）与 AI Agent Skill

本项目在 [`tools/wechat-cli-kit/`](tools/wechat-cli-kit/) 提供了可独立安装和分发的**双模式只读 CLI + Agent Skill**：

- **自动双模式切换（`--mode auto`，默认）**：
  - 检测到本机运行着桌面版/后端（`http://127.0.0.1:10392`）时，自动走 **API 模式**；
  - 未安装或未启动桌面版时，自动切换为 **独立本地模式**（内置纯 Python SQLCipher 4.0 解密 + 增量 WAL 补丁）。

### 一键安装（CLI + 全局 Skill）

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\wechat-cli-kit\install.ps1
```

如需打包成免 Python 的单文件 Windows 可执行程序（`tools/wechat-cli-kit/dist/wechat-cli.exe`）：

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\wechat-cli-kit\build-exe.ps1
```

### 常用命令示例

```powershell
# 独立本地模式首次配置（仅未启动桌面版时需要）
wechat-cli init --from-keys-file "path\to\account_keys.json"
# 或：wechat-cli init --db-storage "path\to\db_storage" --key "<64位十六进制密钥>"

# 查询状态、账号、会话、联系人、消息、搜索与朋友圈（加 --json 供脚本/Agent 解析）
wechat-cli status
wechat-cli --json sessions --limit 20
wechat-cli --json contacts -q "张三"
wechat-cli --json messages "张三" --limit 50
wechat-cli --json search "关键词" --limit 30
wechat-cli --json sns --limit 20
```

详细用法见 [`tools/wechat-cli-kit/README.md`](tools/wechat-cli-kit/README.md) 与 [`.agents/skills/wechat-cli/SKILL.md`](.agents/skills/wechat-cli/SKILL.md)。

## 语音模型下载源

在「设置 → 语音转文字 → 模型下载源」可切换官方源（Hugging Face）与国内镜像（[HF-Mirror](https://hf-mirror.com)）。默认使用官方源，选择会自动保存并用于后续从模型列表发起的下载；已开始的下载保持原源。连接超时后可切换来源，再点击模型的下载按钮重试。镜像站在部分网络下会重定向到官方站，应用会遵循这一永久跳转；镜像本身的可用性仍取决于所在网络。

## 安全说明

**重要提醒**:

1. **仅限个人使用**: 此工具仅用于解密您自己的微信数据
2. **密钥安全**: 请妥善保管您的解密密钥，不要泄露给他人
3. **数据隐私**: 解密后的数据包含个人隐私信息，请谨慎处理
4. **合法使用**: 请遵守相关法律法规，不得用于非法目的

## 免责声明

请在充分理解以下内容，并自愿承担相应责任的前提下使用本项目：

1. **项目性质**

   本项目为独立开发的非官方开源工具，与微信、腾讯及其关联主体不存在隶属、授权、合作或认可关系。相关产品名称和商标归其权利人所有。

2. **合法使用**

   本项目仅可用于处理使用者本人合法持有、管理或已经取得明确授权访问的数据。使用者应遵守适用的法律法规、软件许可协议、平台规则和隐私保护义务。

3. **数据与备份**

   使用过程可能涉及本地数据库、密钥、聊天记录、媒体文件、微信进程和系统接口。开始前请备份重要数据、密钥及配置，并自行负责密钥保管、数据安全和隐私保护。

4. **兼容性与运行风险**

   客户端版本变化、内存扫描、Hook、第三方组件及其他本地处理流程，可能导致账号提醒、功能失效、处理失败、文件异常或其他不可预期结果。本项目不保证对未来微信版本持续兼容。

5. **责任范围**

   本项目按现状提供，不对功能的准确性、完整性、稳定性或持续可用性作出明示或默示保证。在适用法律允许的范围内，因使用、误用、版本不兼容、操作中断或第三方策略变化产生的损失和后果，由使用者自行承担。

使用或继续使用本项目，即表示使用者已经阅读、理解并同意以上内容，并愿意对自己的操作及其结果负责。

## 致谢

1. **[H3CoF6](https://github.com/H3CoF6)**
2. **[echotrace](https://github.com/ycccccccy/echotrace)**
3. **[WeFlow](https://github.com/hicccc77/WeFlow)**
4. **[wx_key](https://github.com/ycccccccy/wx_key)**
5. **[wechat-dump-rs](https://github.com/0xlane/wechat-dump-rs)**
6. **[oh-my-wechat](https://github.com/chclt/oh-my-wechat)**
7. **[vue3-wechat-tool](https://github.com/Ele-Cat/vue3-wechat-tool)**
8. **[wx-dat](https://github.com/waaaaashi/wx-dat)**
9. **[Ritsu](https://xhslink.com/m/7YJUsd1sgyF)**
10. **[recarto404](https://github.com/recarto404)**
11. **[xiaoshengbao](https://github.com/xiaoshengbao)**

## 贡献

欢迎提交Issue和Pull Request来改进这个项目。
