#!/usr/bin/env python
"""把内网 GitLab 的 main 镜像到 GitHub。

为什么需要这个脚本：
  交付主库是内网 GitLab（http://10.20.24.156/shizm/etf-invest.git）——LoopForge 的
  agent 全跑在 156 的沙箱里，那台机器没有外网（实测 curl github.com 返回 000），
  所以平台项目必须继续指向 GitLab，否则 clone/push 全失败。
  GitHub（https://github.com/jnshiyan/etf-invest.git）是公开副本，由本机定时推送。

本机约定：
  - 到 GitHub 走代理（git 全局 http.proxy=127.0.0.1:7890），凭据由 Windows 凭据管理器给；
  - 到内网 GitLab 必须绕过代理，所以对这个 remote 一律加 `-c http.proxy=`。

用法：
  python scripts/mirror-github.py            # 同步一次（默认）
  python scripts/mirror-github.py --status   # 只看两边差多少，不推
  python scripts/mirror-github.py --force    # 非快进时强制覆盖 GitHub main

退出码：0 正常（含"已是最新"），1 有错误。
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LOG_DIR = REPO / ".mirror"
LOG_FILE = LOG_DIR / "mirror.log"
LOCK_FILE = LOG_DIR / "mirror.lock"

SRC = "origin"   # 内网 GitLab
DST = "github"   # 公开副本
BRANCH = "main"

# 计划任务用 pythonw.exe 起，自己没控制台；此时再 spawn git.exe，Windows 会给每个子进程
# 新建一个控制台窗口（默认终端是 Windows Terminal，就表现为每隔几分钟弹一个标签页）。
# CREATE_NO_WINDOW 让它无窗口跑。
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def log(msg: str) -> None:
    LOG_DIR.mkdir(exist_ok=True)
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    # 日志只留最近 500 行，别无限长
    lines = LOG_FILE.read_text(encoding="utf-8").splitlines()
    if len(lines) > 500:
        LOG_FILE.write_text("\n".join(lines[-500:]) + "\n", encoding="utf-8")


def git(*args: str, proxy_off: bool = False, check: bool = False) -> subprocess.CompletedProcess:
    cmd = ["git"]
    if proxy_off:
        cmd += ["-c", "http.proxy=", "-c", "https.proxy="]
    cmd += list(args)
    res = subprocess.run(
        cmd,
        cwd=REPO,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        creationflags=NO_WINDOW,
    )
    if check and res.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} 失败：{(res.stderr or res.stdout).strip()[:400]}")
    return res


def rev(remote: str, ref: str) -> str | None:
    res = git("rev-parse", f"{remote}/{ref}", proxy_off=(remote == SRC))
    return res.stdout.strip() if res.returncode == 0 else None


def main() -> int:
    status_only = "--status" in sys.argv
    force = "--force" in sys.argv

    LOG_DIR.mkdir(exist_ok=True)
    if LOCK_FILE.exists():
        age = time.time() - LOCK_FILE.stat().st_mtime
        if age < 600:
            print("上一次同步还在跑（锁未释放），跳过本轮")
            return 0
        log("清掉超过 10 分钟的僵尸锁")
    LOCK_FILE.write_text(str(time.time()), encoding="utf-8")

    try:
        # 1) 取两边的 main
        git("fetch", "--quiet", SRC, BRANCH, proxy_off=True, check=True)
        src = rev(SRC, BRANCH)
        if not src:
            log(f"错误：{SRC}/{BRANCH} 不存在")
            return 1

        fetch_dst = git("fetch", "--quiet", DST, BRANCH)
        dst = rev(DST, BRANCH) if fetch_dst.returncode == 0 else None

        if status_only:
            behind = git("rev-list", "--count", f"{DST}/{BRANCH}..{SRC}/{BRANCH}").stdout.strip() if dst else "全部"
            log(f"状态：GitLab {BRANCH}={src[:8]} / GitHub {BRANCH}={(dst or '空')[:8]} / 待推 {behind} 个提交")
            return 0

        if dst == src:
            log(f"已是最新（{src[:8]}），跳过")
            return 0

        # 2) 推过去（先不强制；非快进说明 GitHub 上有人动过，交给人判断）
        push_args = ["push", "--quiet", DST, f"{SRC}/{BRANCH}:refs/heads/{BRANCH}"]
        if force:
            push_args.insert(2, "--force")
        res = git(*push_args)
        if res.returncode != 0:
            err = (res.stderr or res.stdout).strip().splitlines()[-1] if (res.stderr or res.stdout).strip() else "未知错误"
            log(f"推送失败：{err}")
            return 1

        log(f"已同步 GitLab {src[:8]} → GitHub {BRANCH}")
        return 0
    except Exception as e:  # noqa: BLE001
        log(f"异常：{e}")
        return 1
    finally:
        LOCK_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
