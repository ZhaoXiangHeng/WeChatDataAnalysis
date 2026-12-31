"""Daemon lifecycle manager for the shared WeChatDataAnalysis backend."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from .api_backend import ApiBackend


def config_dir() -> Path:
    override = str(os.environ.get("WECHAT_CLI_HOME", "") or "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".wechat-cli"


def pid_file() -> Path:
    return config_dir() / "daemon.pid"


def log_file() -> Path:
    return config_dir() / "daemon.log"


def discover_backend_command() -> tuple[list[str], Path] | None:
    """Locate a local WeChatDataAnalysis backend executable or source entrypoint."""
    # 1. Explicit env override.
    explicit = str(os.environ.get("WECHAT_TOOL_BACKEND_EXE", "") or "").strip()
    if explicit:
        p = Path(explicit).expanduser()
        if p.is_file():
            return [str(p)], p.parent

    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        # Layout A: standalone CLI kit (wechat-cli.exe + wechat-backend.exe side by side)
        candidates.append(exe_dir / "wechat-backend.exe")
        # Layout B: bundled inside desktop app (resources/cli/wechat-cli.exe -> resources/backend/wechat-backend.exe)
        candidates.append(exe_dir.parent / "backend" / "wechat-backend.exe")
    else:
        here = Path(__file__).resolve()
        if len(here.parents) >= 4:
            repo_root = here.parents[3]
            candidates.append(repo_root / "desktop" / "resources" / "backend" / "wechat-backend.exe")
            candidates.append(repo_root / "main.py")

    # 3. Standard Windows installation directories.
    local_app = str(os.environ.get("LOCALAPPDATA", "") or "").strip()
    prog_files = str(os.environ.get("ProgramFiles", r"C:\Program Files") or r"C:\Program Files").strip()
    if local_app:
        candidates.append(Path(local_app) / "wechat-cli" / "bin" / "wechat-backend.exe")
        candidates.append(
            Path(local_app) / "Programs" / "WeChatDataAnalysis" / "resources" / "backend" / "wechat-backend.exe"
        )
    candidates.append(
        Path(prog_files) / "WeChatDataAnalysis" / "resources" / "backend" / "wechat-backend.exe"
    )

    for cand in candidates:
        try:
            if not cand.is_file():
                continue
            if cand.suffix.lower() == ".exe":
                return [str(cand)], cand.parent
            if cand.name == "main.py" and shutil.which("uv"):
                return ["uv", "run", "--no-sync", str(cand)], cand.parent
        except OSError:
            continue
    return None


def _read_pid_record() -> dict[str, Any] | None:
    pf = pid_file()
    if not pf.is_file():
        return None
    try:
        data = json.loads(pf.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _write_pid_record(pid: int, command: list[str], api_base: str) -> None:
    pf = pid_file()
    pf.parent.mkdir(parents=True, exist_ok=True)
    pf.write_text(
        json.dumps({"pid": pid, "command": command, "apiBase": api_base}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def daemon_status(api_base: str) -> dict[str, Any]:
    api = ApiBackend(api_base)
    online = api.is_available(probe_timeout=0.5)
    rec = _read_pid_record() or {}
    found = discover_backend_command()
    return {
        "running": online,
        "apiBase": api_base,
        "managedPid": rec.get("pid"),
        "backendAvailable": found is not None,
        "backendCommand": found[0] if found else None,
        "logFile": str(log_file()),
    }


def daemon_start(api_base: str, *, wait_seconds: float = 30.0) -> dict[str, Any]:
    api = ApiBackend(api_base)
    if api.is_available(probe_timeout=0.5):
        return {"status": "already_running", **daemon_status(api_base)}

    found = discover_backend_command()
    if found is None:
        raise RuntimeError(
            "未在本机找到 wechat-backend.exe。\n"
            "请下载完整的 wechat-cli-windows-x64.zip 或安装 WeChatDataAnalysis 桌面版，"
            "或通过环境变量 WECHAT_TOOL_BACKEND_EXE 指定路径。"
        )
    cmd, cwd = found
    env = dict(os.environ)
    env.pop("WECHAT_TOOL_DESKTOP_PARENT_PID", None)
    env.setdefault("WECHAT_TOOL_ALLOW_NO_NATIVE", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")

    lf = log_file()
    lf.parent.mkdir(parents=True, exist_ok=True)
    log_handle = lf.open("ab")
    creationflags = 0
    if sys.platform == "win32":
        creationflags = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=log_handle,
            creationflags=creationflags,
            close_fds=True,
        )
    finally:
        log_handle.close()

    _write_pid_record(proc.pid, cmd, api_base)

    deadline = time.monotonic() + max(1.0, float(wait_seconds))
    while time.monotonic() < deadline:
        if api.is_available(probe_timeout=0.4):
            return {"status": "started", "pid": proc.pid, **daemon_status(api_base)}
        if proc.poll() is not None:
            raise RuntimeError(
                f"后台守护进程提前退出 (code={proc.returncode})，请查看日志：{lf}"
            )
        time.sleep(0.35)

    raise RuntimeError(f"等待后台守护进程就绪超时 ({wait_seconds}s)，请查看日志：{lf}")


def daemon_stop() -> dict[str, Any]:
    rec = _read_pid_record()
    if not rec or not rec.get("pid"):
        return {"status": "not_managed", "message": "未找到由 wechat-cli 启动的守护进程记录。"}
    pid = int(rec["pid"])
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                check=False,
            )
        else:
            os.kill(pid, 15)
    finally:
        try:
            pid_file().unlink()
        except OSError:
            pass
    return {"status": "stopped", "pid": pid}
