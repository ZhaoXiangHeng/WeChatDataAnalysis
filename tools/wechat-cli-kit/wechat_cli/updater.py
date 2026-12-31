"""Self-update support for wechat-cli against GitHub Releases."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from . import __version__

DEFAULT_UPDATE_REPO = "ZhaoXiangHeng/WeChatDataAnalysis"
WINDOWS_ASSET_NAME = "wechat-cli-windows-x64.zip"


def _update_repo() -> str:
    return str(os.environ.get("WECHAT_CLI_UPDATE_REPO", DEFAULT_UPDATE_REPO) or DEFAULT_UPDATE_REPO).strip()


def _parse_version(raw: str) -> tuple[int, ...]:
    cleaned = str(raw or "").strip().lstrip("vV")
    nums = [int(part) for part in re.findall(r"\d+", cleaned)]
    return tuple(nums) if nums else (0,)


def _is_newer(latest: str, current: str) -> bool:
    a = _parse_version(latest)
    b = _parse_version(current)
    max_len = max(len(a), len(b))
    a_pad = a + (0,) * (max_len - len(a))
    b_pad = b + (0,) * (max_len - len(b))
    return a_pad > b_pad


def cleanup_old_binary() -> None:
    """Remove leftover ``wechat-cli.exe.old`` from a previous self-update on Windows."""
    if not getattr(sys, "frozen", False):
        return
    try:
        old_path = Path(f"{sys.executable}.old")
        if old_path.is_file():
            old_path.unlink()
    except OSError:
        pass


def check_for_update(*, timeout: float = 15.0) -> dict[str, Any]:
    repo = _update_repo()
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"wechat-cli/{__version__}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            release = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"检查更新失败（GitHub API HTTP {exc.code}）。") from exc
    except Exception as exc:
        raise RuntimeError(f"检查更新失败：{exc}") from exc

    tag = str(release.get("tag_name") or "").strip()
    latest_version = tag.lstrip("vV")
    asset_url = ""
    asset_size = 0
    for asset in release.get("assets") or []:
        if str(asset.get("name") or "") == WINDOWS_ASSET_NAME:
            asset_url = str(asset.get("browser_download_url") or "")
            asset_size = int(asset.get("size") or 0)
            break

    return {
        "repo": repo,
        "currentVersion": __version__,
        "latestVersion": latest_version,
        "tagName": tag,
        "hasUpdate": _is_newer(latest_version, __version__),
        "releaseUrl": str(release.get("html_url") or ""),
        "publishedAt": str(release.get("published_at") or ""),
        "assetName": WINDOWS_ASSET_NAME,
        "assetUrl": asset_url,
        "assetSize": asset_size,
        "isFrozenExe": bool(getattr(sys, "frozen", False)),
    }


def _sync_skill_file(src_skill: Path) -> str:
    if not src_skill.is_file():
        return ""
    target_dir = Path.home() / ".agents" / "skills" / "wechat-cli"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / "SKILL.md"
    shutil.copy2(src_skill, target)
    return str(target)


def apply_update(*, force: bool = False, timeout: float = 180.0) -> dict[str, Any]:
    info = check_for_update()
    if not info["hasUpdate"] and not force:
        return {"status": "up_to_date", **info}

    repo = info["repo"]
    # 1. Frozen single-file Windows executable -> download zip and hot-swap exe + Skill.
    if getattr(sys, "frozen", False):
        asset_url = info.get("assetUrl") or ""
        if not asset_url:
            raise RuntimeError(
                f"Release {info['tagName']} 中未找到 {WINDOWS_ASSET_NAME}，无法自动更新。"
            )
        with tempfile.TemporaryDirectory(prefix="wechat-cli-update-") as td:
            zip_path = Path(td) / WINDOWS_ASSET_NAME
            req = urllib.request.Request(
                asset_url,
                headers={"User-Agent": f"wechat-cli/{__version__}"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp, zip_path.open("wb") as out:
                shutil.copyfileobj(resp, out, length=256 * 1024)

            extract_dir = Path(td) / "extracted"
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(extract_dir)

            new_exe = extract_dir / "dist" / "wechat-cli.exe"
            if not new_exe.is_file():
                raise RuntimeError("下载的更新包中缺少 dist/wechat-cli.exe。")

            current_exe = Path(sys.executable).resolve()
            old_exe = Path(f"{current_exe}.old")
            if old_exe.exists():
                try:
                    old_exe.unlink()
                except OSError:
                    pass
            os.replace(current_exe, old_exe)
            shutil.copy2(new_exe, current_exe)

            # Also update side-by-side wechat-backend.exe if packaged in the zip.
            new_backend = extract_dir / "dist" / "wechat-backend.exe"
            local_backend = current_exe.parent / "wechat-backend.exe"
            if new_backend.is_file() and local_backend.is_file():
                from .daemon import daemon_stop

                daemon_stop()
                shutil.copy2(new_backend, local_backend)
                new_native = extract_dir / "dist" / "native"
                if new_native.is_dir():
                    dst_native = current_exe.parent / "native"
                    if dst_native.exists():
                        shutil.rmtree(dst_native, ignore_errors=True)
                    shutil.copytree(new_native, dst_native)

            updated_skill = _sync_skill_file(extract_dir / "skills" / "wechat-cli" / "SKILL.md")
            return {
                "status": "updated",
                "method": "frozen-exe",
                "binaryPath": str(current_exe),
                "skillPath": updated_skill,
                **info,
            }

    # 2. Installed via uv tool / pip -> upgrade from GitHub subdirectory.
    git_spec = f"git+https://github.com/{repo}.git#subdirectory=tools/wechat-cli-kit"
    if shutil.which("uv"):
        cmd = ["uv", "tool", "install", "--force", "--reinstall", git_spec]
    else:
        cmd = [sys.executable, "-m", "pip", "install", "--user", "--upgrade", git_spec]

    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"执行更新命令失败 ({' '.join(cmd)}):\n{detail}")

    return {
        "status": "updated",
        "method": "package-manager",
        "command": " ".join(cmd),
        **info,
    }


def _remove_standalone_cli_from_user_path() -> bool:
    if sys.platform != "win32":
        return False
    local_app = str(os.environ.get("LOCALAPPDATA", "") or "").strip()
    if not local_app:
        return False
    standalone_bin = str(Path(local_app) / "wechat-cli" / "bin")
    ps = (
        f"$target = '{standalone_bin.replace(chr(39), chr(39) * 2)}'; "
        "$p = [Environment]::GetEnvironmentVariable('Path', 'User'); "
        "if ($p) { "
        "$parts = $p -split ';' | Where-Object { $_ -ne '' -and $_.ToLower() -ne $target.ToLower() }; "
        "[Environment]::SetEnvironmentVariable('Path', ($parts -join ';'), 'User') }"
    )
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
        capture_output=True,
        check=False,
    )
    return True


def install_desktop_app(*, cleanup_standalone: bool = False, timeout: float = 600.0) -> dict[str, Any]:
    """Download and launch the latest Windows desktop installer from GitHub Releases."""
    if sys.platform != "win32":
        raise RuntimeError("`install-desktop` 目前仅支持 Windows。")

    repo = _update_repo()
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"wechat-cli/{__version__}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20.0) as resp:
            release = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as exc:
        raise RuntimeError(f"获取最新桌面版 Release 失败：{exc}") from exc

    tag = str(release.get("tag_name") or "").strip()
    setup_name = ""
    setup_url = ""
    setup_size = 0
    for asset in release.get("assets") or []:
        name = str(asset.get("name") or "")
        if name.lower().endswith("-setup.exe"):
            setup_name = name
            setup_url = str(asset.get("browser_download_url") or "")
            setup_size = int(asset.get("size") or 0)
            break
    if not setup_url:
        raise RuntimeError(f"Release {tag} 中未找到桌面版安装包 (*-Setup.exe)。")

    dest = Path(tempfile.gettempdir()) / setup_name
    dl_req = urllib.request.Request(setup_url, headers={"User-Agent": f"wechat-cli/{__version__}"})
    with urllib.request.urlopen(dl_req, timeout=timeout) as resp, dest.open("wb") as out:
        shutil.copyfileobj(resp, out, length=512 * 1024)

    from .daemon import daemon_stop

    daemon_stop()
    cleaned_path = _remove_standalone_cli_from_user_path() if cleanup_standalone else False
    os.startfile(str(dest))  # type: ignore[attr-defined]

    return {
        "status": "installer_launched",
        "tagName": tag,
        "installerName": setup_name,
        "installerPath": str(dest),
        "installerSize": setup_size,
        "cleanedStandalonePath": cleaned_path,
        "nextStep": "请在弹出的安装向导中完成安装并首次启动桌面版，桌面版会自动注册内置 wechat-cli 与 SKILL.md。",
    }
