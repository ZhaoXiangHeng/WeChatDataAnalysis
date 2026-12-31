# One-click installer for wechat-cli (with bundled daemon) + Agent Skill
$ErrorActionPreference = "Stop"

$KitDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$SkillSrc = Join-Path $KitDir "skills\wechat-cli\SKILL.md"
$SkillTargets = @(
    (Join-Path $HOME ".agents\skills\wechat-cli")
)

Write-Host "=== 1/2 安装 wechat-cli 与后台守护进程 ===" -ForegroundColor Cyan

$BundledExe = Join-Path $KitDir "dist\wechat-cli.exe"
if (Test-Path $BundledExe) {
    $BinDir = Join-Path $env:LOCALAPPDATA "wechat-cli\bin"
    New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
    Copy-Item -Force $BundledExe (Join-Path $BinDir "wechat-cli.exe")

    $BundledBackend = Join-Path $KitDir "dist\wechat-backend.exe"
    if (Test-Path $BundledBackend) {
        Copy-Item -Force $BundledBackend (Join-Path $BinDir "wechat-backend.exe")
        Write-Host "已安装后台守护进程到: $BinDir\wechat-backend.exe" -ForegroundColor Green
    }
    $BundledNative = Join-Path $KitDir "dist\native"
    if (Test-Path $BundledNative) {
        $DstNative = Join-Path $BinDir "native"
        if (Test-Path $DstNative) { Remove-Item -Recurse -Force $DstNative }
        Copy-Item -Recurse -Force $BundledNative $DstNative
    }

    $UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
    if ($UserPath -notlike "*$BinDir*") {
        [Environment]::SetEnvironmentVariable("Path", "$UserPath;$BinDir", "User")
        $env:Path = "$env:Path;$BinDir"
    }
    Write-Host "已安装独立可执行文件到: $BinDir\wechat-cli.exe" -ForegroundColor Green
} elseif (Get-Command uv -ErrorAction SilentlyContinue) {
    uv tool install --force --reinstall $KitDir
    Write-Host "已通过 uv tool install 安装 wechat-cli" -ForegroundColor Green
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    python -m pip install --user --upgrade $KitDir
    Write-Host "已通过 pip install --user 安装 wechat-cli" -ForegroundColor Green
} else {
    throw "未找到预编译的 dist\wechat-cli.exe，且系统未安装 uv 或 python。"
}

Write-Host ""
Write-Host "=== 2/2 安装 Agent Skill ===" -ForegroundColor Cyan
foreach ($Target in $SkillTargets) {
    New-Item -ItemType Directory -Force -Path $Target | Out-Null
    Copy-Item -Force $SkillSrc (Join-Path $Target "SKILL.md")
    Write-Host "已安装 Skill 到: $Target\SKILL.md" -ForegroundColor Green
}

Write-Host ""
Write-Host "安装完成！请新开一个终端窗口测试：" -ForegroundColor Yellow
Write-Host "  wechat-cli status"
Write-Host "  wechat-cli sessions --limit 10"
