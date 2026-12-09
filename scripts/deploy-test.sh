#!/usr/bin/env bash
# 在 10.20.24.156（测试机）上执行：拉代码 -> 构建镜像 -> 起容器 -> 等健康检查
#
#   ./scripts/deploy-test.sh              # 部署/更新
#   ./scripts/deploy-test.sh --seed       # 部署后首次灌数据（约 2~4 分钟，需出网）
#   ./scripts/deploy-test.sh --db /tmp/market.duckdb   # 用本地库覆盖（服务器不能出网时）
#
# 约定：代码在 $APP_DIR，compose 项目名 etf-invest，端口取 ETFINVEST_PUBLISH（默认 18848）。
set -euo pipefail

APP_DIR="${APP_DIR:-$HOME/etf-invest}"
BRANCH="${BRANCH:-dev}"          # main 被保护时用 dev；解保护后改 main 即可
COMPOSE="docker compose"
PUBLISH="${ETFINVEST_PUBLISH:-18848}"
SEED=0
DB_FILE=""

while [ $# -gt 0 ]; do
  case "$1" in
    --seed) SEED=1; shift ;;
    --db) DB_FILE="${2:?--db 需要文件路径}"; shift 2 ;;
    --branch) BRANCH="${2:?--branch 需要分支名}"; shift 2 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done

say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }

say "代码同步（$APP_DIR @ $BRANCH）"
if [ -d "$APP_DIR/.git" ]; then
  git -C "$APP_DIR" fetch --prune origin
  git -C "$APP_DIR" checkout "$BRANCH"
  git -C "$APP_DIR" reset --hard "origin/$BRANCH"
else
  mkdir -p "$(dirname "$APP_DIR")"
  git clone --branch "$BRANCH" http://10.20.24.156/shizm/etf-invest.git "$APP_DIR"
fi
git -C "$APP_DIR" --no-pager log --oneline -1

cd "$APP_DIR"

if [ -n "$DB_FILE" ]; then
  say "用 $DB_FILE 覆盖卷里的 duckdb（先停服务，避免双写）"
  $COMPOSE stop web || true
  docker run --rm -v etf-invest_etf-data:/data -v "$(cd "$(dirname "$DB_FILE")" && pwd)":/src:ro \
    alpine sh -c "cp /src/$(basename "$DB_FILE") /data/market.duckdb && rm -f /data/market.duckdb.wal"
fi

say "构建并启动（对外端口 $PUBLISH）"
ETFINVEST_PUBLISH="$PUBLISH" $COMPOSE up -d --build

say "等健康检查（最多 90s）"
for i in $(seq 1 45); do
  if curl -fsS "http://127.0.0.1:$PUBLISH/api/health" >/dev/null 2>&1; then
    curl -s "http://127.0.0.1:$PUBLISH/api/health"; echo
    break
  fi
  [ "$i" = 45 ] && { echo "健康检查失败，日志：" >&2; $COMPOSE logs --tail 60 web >&2; exit 1; }
  sleep 2
done

if [ "$SEED" = 1 ]; then
  say "灌数据（44 个指数 + 10Y 国债，容器需要能出网）"
  $COMPOSE run --rm seed
fi

say "完成：http://10.20.24.156:$PUBLISH"
$COMPOSE ps
