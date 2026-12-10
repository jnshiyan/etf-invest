#!/usr/bin/env bash
# 监听 origin/main：有新提交就自动构建并上线 156 的测试环境（18848）。
#
# 由 cron 每分钟调用一次；人工也可直接跑：
#   ./scripts/auto-deploy.sh            # 有更新才部署
#   ./scripts/auto-deploy.sh --force    # 忽略状态，强制部署当前 origin/main
#   ./scripts/auto-deploy.sh --status    # 只看状态，不动线上
#
# 状态与日志都在 $APP_DIR/.auto-deploy/ 下，不进 git。
set -uo pipefail

APP_DIR="${APP_DIR:-/opt/etf-invest}"
BRANCH="${BRANCH:-main}"
PORT="${ETFINVEST_PUBLISH:-18848}"
STATE_DIR="$APP_DIR/.auto-deploy"
STATE="$STATE_DIR/deployed-sha"
FAILED="$STATE_DIR/failed-sha"
LOG="$STATE_DIR/deploy.log"
LOCK="$STATE_DIR/.lock"
MAX_LOG_LINES=2000
HEALTH_TRIES=30

say() { printf '%s %s\n' "$(date '+%F %T')" "$*" | tee -a "$LOG"; }

mkdir -p "$STATE_DIR"
touch "$LOG"

if [ "${1:-}" = "--status" ]; then
  say "远端 $BRANCH=$(cd "$APP_DIR" && git ls-remote origin "refs/heads/$BRANCH" | cut -f1)"
  say "已部署=$(cat "$STATE" 2>/dev/null || echo 未知)  上次失败=$(cat "$FAILED" 2>/dev/null || echo 无)"
  exit 0
fi

# 同一时间只允许一个部署，避免 cron 叠上去；锁超过 60 分钟视为上次部署被强杀留下的僵尸锁
if [ -d "$LOCK" ] && [ -n "$(find "$LOCK" -maxdepth 0 -mmin +60 2>/dev/null)" ]; then
  say "清理僵尸部署锁（超过 60 分钟）"
  rmdir "$LOCK" 2>/dev/null || true
fi
if ! mkdir "$LOCK" 2>/dev/null; then
  exit 0
fi
trap 'rmdir "$LOCK" 2>/dev/null' EXIT

# 156 上的 git 只有 1.8.3，不支持 git -C，统一 cd 进目录
remote="$(cd "$APP_DIR" && git ls-remote origin "refs/heads/$BRANCH" 2>/dev/null | cut -f1)"
if [ -z "$remote" ]; then
  exit 0   # 网络抖动，下次再说
fi
last="$(cat "$STATE" 2>/dev/null || true)"

if [ "${1:-}" != "--force" ] && [ "$remote" = "$last" ]; then
  exit 0
fi
if [ "${1:-}" != "--force" ] && [ "$remote" = "$(cat "$FAILED" 2>/dev/null || true)" ]; then
  exit 0   # 这个提交已经试过并失败，等新提交或人工 --force
fi

health() {
  for _ in $(seq 1 "$HEALTH_TRIES"); do
    code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/api/health" || true)"
    [ "$code" = "200" ] && return 0
    sleep 4
  done
  return 1
}

say "检测到 $BRANCH=$remote（已部署 ${last:-无}），开始构建部署"
if BRANCH="$BRANCH" bash "$APP_DIR/scripts/deploy-test.sh" >>"$LOG" 2>&1 && health; then
  echo "$remote" >"$STATE"
  rm -f "$FAILED"
  say "部署完成 http://127.0.0.1:$PORT/api/health 正常，$BRANCH=$remote"
else
  say "部署或健康检查失败，$BRANCH=$remote 记为失败；回滚到 ${last:-无}"
  echo "$remote" >"$FAILED"
  if [ -n "$last" ]; then
    # 回滚：把工作区拉回上一个可用提交再构建一次
    ( cd "$APP_DIR" && git fetch -q origin "$BRANCH" && git reset -q --hard "$last" \
      && BRANCH="$BRANCH" bash scripts/deploy-test.sh >>"$LOG" 2>&1 ) && health \
      && say "已回滚到 $last 并恢复健康" \
      || say "回滚也失败了，需要人工介入：$APP_DIR"
  fi
fi

# 日志截断，只留最近的
if [ "$(wc -l <"$LOG")" -gt "$MAX_LOG_LINES" ]; then
  tail -n "$MAX_LOG_LINES" "$LOG" >"$LOG.tmp" && mv "$LOG.tmp" "$LOG"
fi
