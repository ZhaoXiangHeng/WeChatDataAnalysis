# Build a standalone zero-dependency single-file Windows executable (dist\wechat-cli.exe)
$ErrorActionPreference = "Stop"

$KitDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Push-Location $KitDir
try {
    $Entry = Join-Path $KitDir "wechat_cli\__main__.py"
    $ExtraArgs = @(
        "--onefile", "--clean", "--name", "wechat-cli",
        "--paths", $KitDir
    )
    if (Get-Command uv -ErrorAction SilentlyContinue) {
        uv run --with pyinstaller pyinstaller @ExtraArgs $Entry
    } else {
        python -m PyInstaller @ExtraArgs $Entry
    }
    Write-Host ""
    Write-Host "打包完成: $(Join-Path $KitDir 'dist\wechat-cli.exe')" -ForegroundColor Green
} finally {
    Pop-Location
}
