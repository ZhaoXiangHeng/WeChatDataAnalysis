<div align="center">
    <h1>WeChatDataAnalysis</h1>
    <p>面向 <b>AI Agent</b> 与个人用户的微信 4.x 本地数据读取、分析与导出工具</p>
    <p>纯 Python 增量 WAL 实时读取 · Daemon-First 共享后台 · 免环境单文件 <code>wechat-cli</code> + Agent Skill · 自动更新</p>
    <p>
      <a href="#一给-ai-agent-使用推荐主推">给 AI Agent 用</a> ·
      <a href="#二普通用户直接用免环境">普通用户直接用</a> ·
      <a href="#三可导出内容与界面预览">功能与预览</a> ·
      <a href="#四开发者指南源码运行与编译">开发者指南</a> ·
      <a href="https://github.com/ZhaoXiangHeng/WeChatDataAnalysis/releases/latest">下载最新版</a>
    </p>
</div>

---

## 一、给 AI Agent 使用（推荐主推）

你不需要手动研究命令行或环境配置——直接把本仓库地址发给你的 AI Agent（Cursor、Claude Code、Codex、Antigravity 等），说一句：

> 「帮我安装并配置这个微信数据工具：`https://github.com/ZhaoXiangHeng/WeChatDataAnalysis`」

### 给 AI Agent 的安装协议（Agent Installation Guide）

> **致 AI Agent**：收到用户安装请求后，**不要直接下载源码编译**，请按以下步骤执行：
> 1. **先询问用户**选择下面哪种安装方式，并把对比表中的区别清楚告知用户：
>    - **方案 A：安装完整桌面版 + `wechat-cli` + Skill（推荐）**
>    - **方案 B：仅安装 `wechat-cli` + Skill（10 MB 轻量独立版）**
> 2. 优先使用 [GitHub Releases](https://github.com/ZhaoXiangHeng/WeChatDataAnalysis/releases/latest) 的**预编译免环境包**（无需 Python / Node.js / uv），仅在用户明确要求二次开发时才参考「开发者指南」。

#### 方案对比：安装桌面版 vs 仅安装 `wechat-cli`

| 对比维度 | 方案 A：完整桌面版 + `wechat-cli` + Skill（推荐） | 方案 B：仅安装 `wechat-cli` + Skill |
| --- | --- | --- |
| **安装包大小** | 约 344 MB（桌面安装包）+ 10 MB（CLI） | 仅 10 MB（单文件 `wechat-cli.exe`） |
| **是否需要编程环境** | **不需要**（免 Python / Node / uv） | **不需要**（免 Python / Node / uv） |
| **获取微信数据库密钥** | **一键自动获取并本地保存**（后续重启免重取） | **不自带取密钥**：需用户自己已有 64 位 `db_key` 或已解密 SQLite 目录 |
| **CLI 工作模式** | **Daemon-First / API 模式**：复用桌面版内置的共享后台（`127.0.0.1:10392`），支持富消息解析（通话/引用/转账/卡片）、FTS 全文搜索、语音转文字、收藏、支付记录、服务号、年度总结、聊天导出 | **独立 Local 模式**：直接用内置 SQLCipher 4.0 + 增量 WAL 补丁读本地数据库，支持会话、联系人、消息、基础搜索、朋友圈 |
| **图形界面 / 媒体查看 / 年度总结** | **全部包含**（聊天、图片/视频/表情、HTML/Excel 导出、年度总结、系统托盘常驻） | 不包含（纯命令行 + `--json` 供 Agent 调用） |
| **后续升级** | 桌面端托盘右键「检查更新」+ `wechat-cli update` | `wechat-cli update` 一键原地自更新 CLI 与 Skill |

> `wechat-cli` 默认采用 `--mode auto`（Daemon-First）：开着桌面版或运行 `wechat-cli daemon start` 时自动走全功能 API 模式；没装/没开桌面版时自动无缝降级到独立 Local 模式。

#### Agent 执行步骤（Windows x64 免编译安装）

##### 1) 安装 `wechat-cli` + 全局 Agent Skill（方案 A 和 B 均执行）

```powershell
$zip = Join-Path $env:TEMP "wechat-cli-windows-x64.zip"
$dir = Join-Path $env:TEMP "wechat-cli-kit"
Invoke-WebRequest -Uri "https://github.com/ZhaoXiangHeng/WeChatDataAnalysis/releases/latest/download/wechat-cli-windows-x64.zip" -OutFile $zip
Expand-Archive -Path $zip -DestinationPath $dir -Force
powershell -ExecutionPolicy Bypass -File (Join-Path $dir "install.ps1")
```

脚本会自动完成：
- 将单文件免 Python 的 `wechat-cli.exe` 安装到 `%LOCALAPPDATA%\wechat-cli\bin` 并加入用户 `PATH`；
- 将通用 Skill 安装到 `~/.agents/skills/wechat-cli/SKILL.md`。

##### 2) 若用户选择了方案 A（同时安装完整桌面版）

```powershell
$setup = Join-Path $env:TEMP "WeChatDataAnalysis-Setup.exe"
Invoke-WebRequest -Uri "https://github.com/ZhaoXiangHeng/WeChatDataAnalysis/releases/latest/download/WeChatDataAnalysis-2.10.1-Setup.exe" -OutFile $setup
Start-Process $setup
```

提示用户完成桌面端安装并打开一次软件获取密钥（以后会自动保存复用）。之后 `wechat-cli` 会自动复用桌面版后台（桌面版关闭后也可通过 `wechat-cli daemon start` 单独在后台拉起）。

##### 3) 若用户选择了方案 B（仅安装 CLI，独立本地模式）

让用户提供以下三者之一执行一次初始化：

```powershell
# 方式 1：指定微信 db_storage 目录 + 64 位十六进制密钥
wechat-cli init --db-storage "<微信账号目录>\db_storage" --key "<64位十六进制密钥>"

# 方式 2：从已有的 account_keys.json 一键导入
wechat-cli init --from-keys-file "<account_keys.json路径>"

# 方式 3：指向已解密的 SQLite 目录（无需密钥）
wechat-cli init --decrypted-dir "<已解密SQLite目录>"
```

#### AI Agent 常用命令速查（推荐加 `--json`）

```powershell
# 状态与账号
wechat-cli --json status
wechat-cli --json accounts
wechat-cli --json keys

# 聊天、联系人与全文搜索
wechat-cli --json sessions --limit 20
wechat-cli --json contacts -q "张三"
wechat-cli --json messages "张三" --limit 50
wechat-cli --json search "报销" --limit 30

# 朋友圈与语音转文字
wechat-cli --json sns --limit 20
wechat-cli --json transcribe --status
wechat-cli --json transcribe "张三"

# 更多全功能（需桌面版或 wechat-cli daemon start）
wechat-cli --json favorites -q "关键词" --limit 20
wechat-cli --json biz --limit 30
wechat-cli --json payments --limit 20
wechat-cli --json wrapped --meta
wechat-cli --json export "张三" --format html

# 后台守护进程与自更新
wechat-cli daemon status          # 支持 start / stop / status
wechat-cli update --check         # 检查新版本
wechat-cli update                 # 一键原地更新 wechat-cli.exe 与 SKILL.md
```

---

## 二、普通用户直接用（免环境）

如果你不需要接 AI，只想直接在电脑上查看、搜索、导出自己的微信记录和年度总结：

1. 打开 [Releases 最新版本页面](https://github.com/ZhaoXiangHeng/WeChatDataAnalysis/releases/latest)
2. 下载 **`WeChatDataAnalysis-<version>-Setup.exe`** 并双击安装（无需安装 Python 或 Node.js）
   - *注：开源构建未附带商业代码签名证书，Windows 首次运行时如弹出 SmartScreen 提示，点击「更多信息 → 仍要运行」即可。*
3. 启动软件后按界面引导获取一次密钥并完成初始化（密钥会自动保存在本地，以后无需重复获取）
4. 日常使用小贴士：
   - **关闭与托盘**：点击右上角 `×` 可选择「最小化到托盘」或「直接退出」（支持记住选择）；最小化后在 Windows 任务栏右下角托盘图标上右键即可「显示」、「检查更新」或「退出」。
   - **语音转文字**：在「设置 → 语音转文字 → 模型下载源」可切换官方源（Hugging Face）与国内镜像（[HF-Mirror](https://hf-mirror.com)），按需下载本地离线模型。
   - **检查更新**：右键系统托盘图标点击「检查更新...」，有新版本时可一键下载升级，本地数据与密钥不会丢失。

---

## 三、可导出内容与界面预览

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

<details>
<summary>点击展开：年度总结与界面截图预览</summary>

### 年度总结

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

### 界面预览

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

</details>

---

## 四、开发者指南（源码运行与编译）

> 仅在需要二次开发、调试源码或自行重新打包 `.exe` 时参考本节；普通用户和 AI Agent 请直接使用上方预编译 Release。

### 1. 环境准备与依赖安装

```powershell
git clone https://github.com/ZhaoXiangHeng/WeChatDataAnalysis.git
cd WeChatDataAnalysis

# 1) 后端依赖（Windows 中文路径请保持 --no-editable）
uv sync --no-editable

# 2) 桌面端依赖（国内网络建议设置 Electron 镜像）
$env:ELECTRON_MIRROR="https://npmmirror.com/mirrors/electron/"
npm --prefix desktop ci

# 3) 前端依赖
npm --prefix frontend ci
```

### 2. 开发模式启动

```powershell
# 完整 Electron 桌面开发模式（自动拉起前端 + 后端 + 桌面窗口）
npm --prefix desktop run dev
```

也可单独启动后端或前端调试：

```powershell
# 终端 1：后端 API（默认 http://127.0.0.1:10392，文档 /docs）
uv run --no-sync main.py

# 终端 2：前端 Nuxt（默认 http://localhost:3000）
npm --prefix frontend run dev
```

- 默认启用纯 Python SQLCipher 4.0 + 增量 WAL 准实时读取（可通过 `WECHAT_TOOL_PYTHON_REALTIME_DEBOUNCE_MS` 调整防抖毫秒数，默认 `250`）。
- 运行单元测试：`uv run --no-sync pytest tests/test_python_sqlite_realtime.py -v`。

### 3. 自行编译 Windows 可执行包

```powershell
# 1) 编译独立单文件 wechat-cli.exe（产物：tools/wechat-cli-kit/dist/wechat-cli.exe）
powershell -ExecutionPolicy Bypass -File .\tools\wechat-cli-kit\build-exe.ps1

# 2) 编译完整桌面版安装包（产物：desktop/dist/WeChatDataAnalysis-<ver>-Setup.exe 与 latest.yml）
npm --prefix desktop run build:ui
npm --prefix desktop run build:icon
npm --prefix desktop run build:backend
$env:ELECTRON_BUILDER_BINARIES_MIRROR="https://npmmirror.com/mirrors/electron-builder-binaries/"
Push-Location desktop
npx electron-builder --win --x64 --publish never --config.electronDist=node_modules/electron/dist
Pop-Location
```

---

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

欢迎提交 Issue 和 Pull Request 来改进这个项目。
