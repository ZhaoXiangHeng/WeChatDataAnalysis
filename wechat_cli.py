#!/usr/bin/env python3
"""WeChatDataAnalysis read-only CLI entrypoint.

Adds the checkout's ``src/`` ahead of ``site-packages`` (matching ``main.py``)
so ``uv run --no-sync wechat_cli.py ...`` always runs the current workspace code.
"""

from __future__ import annotations

import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent / "src"
if SRC_DIR.is_dir():
    if str(SRC_DIR) in sys.path:
        sys.path.remove(str(SRC_DIR))
    sys.path.insert(0, str(SRC_DIR))

from wechat_decrypt_tool.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
