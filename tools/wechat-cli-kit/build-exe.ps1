# Build a standalone single-file Windows executable (dist\wechat-cli.exe)
# Requires Python + pyinstaller (or uv).
$ErrorActionPreference = "Stop"

$KitDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Push-Location $KitDir
try {
    $Entry = Join-Path $KitDir "wechat_cli\__main__.py"
    $ExtraArgs = @(
        "--onefile", "--clean", "--name", "wechat-cli",
        "--paths", $KitDir,
        "--hidden-import", "Crypto.Cipher.AES",
        "--hidden-import", "zstandard"
    )
    if (Get-Command uv -ErrorAction SilentlyContinue) {
        uv run --with pyinstaller --with pycryptodome --with zstandard pyinstaller @ExtraArgs $Entry
    } else {
        python -m PyInstaller @ExtraArgs $Entry
    }
    Write-Host ""
    Write-Host "打包完成: $(Join-Path $KitDir 'dist\wechat-cli.exe')" -ForegroundColor Green
    Write-Host "现在可以把整个 wechat-cli-kit 文件夹压缩发给同学，运行 install.ps1 即可免 Python 安装。" -ForegroundColor Yellow
} finally {
    Pop-Location
}
