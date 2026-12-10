"""路径与运行配置。"""
from __future__ import annotations

import os
from pathlib import Path

PKG_DIR = Path(__file__).resolve().parent


def _repo_root() -> Path:
    """源码运行时的工程根目录；安装后回落到用户目录。"""
    env = os.environ.get("ETFINVEST_HOME")
    if env:
        return Path(env).expanduser().resolve()
    for cand in PKG_DIR.parents:
        if (cand / "pyproject.toml").exists():
            return cand
    return Path.cwd()


def read_version() -> str:
    """仓库根 VERSION 文件内容（如 0.1.0+20261210）；读不到/为空返回 unknown，绝不抛错。"""
    try:
        text = (_repo_root() / "VERSION").read_text(encoding="utf-8").strip()
    except Exception:  # noqa: BLE001 — VERSION 缺失/权限问题都不该影响健康检查
        return "unknown"
    return text or "unknown"


class Settings:
    def __init__(self) -> None:
        self.root = _repo_root()
        self.data_dir = Path(
            os.environ.get("ETFINVEST_DATA", self.root / "data")
        ).expanduser()
        self.db_path = Path(
            os.environ.get("ETFINVEST_DB", self.data_dir / "market.duckdb")
        ).expanduser()
        self.raw_dir = self.data_dir / "raw"
        self.static_dir = self._resolve_static_dir()
        self.host = os.environ.get("ETFINVEST_HOST", "127.0.0.1")
        self.port = int(os.environ.get("ETFINVEST_PORT", "8848"))
        self.http_timeout = float(os.environ.get("ETFINVEST_HTTP_TIMEOUT", "40"))

    def _resolve_static_dir(self) -> Path | None:
        env = os.environ.get("ETFINVEST_STATIC")
        cands = []
        if env:
            cands.append(Path(env).expanduser())
        cands += [
            PKG_DIR / "web" / "dist",
            self.root / "web" / "dist",
        ]
        for c in cands:
            if (c / "index.html").exists():
                return c
        return None

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.raw_dir.mkdir(parents=True, exist_ok=True)


settings = Settings()
