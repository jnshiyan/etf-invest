#!/usr/bin/env bash
# 在 10.20.24.156（测试机）上执行：拉代码 -> 构建镜像 -> 起容器 -> 等健康检查
#
#   ./scripts/deploy-test.sh                             # 部署/更新
#   ./scripts/deploy-test.sh --db /tmp/market.duckdb     # 再用本地库覆盖卷里的数据（服务器不出网时用）
#   ./scripts/deploy-test.sh --seed                      # 部署后灌数据（约 2~4 分钟，容器需出网）
#
# 约定：代码在 $APP_DIR，compose 项目名 etf-invest，端口取 ETFINVEST_PUBLISH（默认 18848）。
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/etf-invest}"
BRANCH="${BRANCH:-dev}"
COMPOSE="docker compose"
PUBLISH="${ETFINVEST_PUBLISH:-18848}"
TAG="${ETFINVEST_TAG:-test}"
IMAGE="etf-invest:$TAG"
VOLUME="etf-invest_etf-data"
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

say() { printf '\n==> %s\n' "$*"; }

say "代码同步（$APP_DIR @ $BRANCH）"
if [ -d "$APP_DIR/.git" ]; then
  # 测试机 git 只有 1.8.3（不支持 git -C），统一进目录执行
  cd "$APP_DIR"
  git fetch --prune origin
  git checkout -q "$BRANCH"
  git reset -q --hard "origin/$BRANCH"
else
  mkdir -p "$(dirname "$APP_DIR")"
  git clone -q --branch "$BRANCH" http://10.20.24.156/shizm/etf-invest.git "$APP_DIR"
  cd "$APP_DIR"
fi
git --no-pager log --oneline -1

cd "$APP_DIR"

say "构建并启动（对外端口 $PUBLISH）"
# 注入当前提交，/api/health 的 commit 字段用于部署验证（取不到不阻塞部署）
GIT_COMMIT="$(git rev-parse HEAD 2>/dev/null || echo unknown)"
export GIT_COMMIT
ETFINVEST_PUBLISH="$PUBLISH" ETFINVEST_TAG="$TAG" $COMPOSE up -d --build

wait_health() {
  for i in $(seq 1 45); do
    if curl -fsS "http://127.0.0.1:$PUBLISH/api/health" >/dev/null 2>&1; then
      curl -s "http://127.0.0.1:$PUBLISH/api/health"; echo
      return 0
    fi
    sleep 2
  done
  echo "健康检查失败，日志：" >&2
  $COMPOSE logs --tail 60 web >&2
  return 1
}

say "等健康检查"
wait_health

if [ -n "$DB_FILE" ]; then
  say "用 $DB_FILE 覆盖卷里的 duckdb（先停服务，DuckDB 不能双写）"
  SRC_DIR="$(cd "$(dirname "$DB_FILE")" && pwd)"
  $COMPOSE stop web >/dev/null
  docker run --rm -v "$VOLUME":/data -v "$SRC_DIR":/src:ro "$IMAGE" \
    sh -c "cp /src/$(basename "$DB_FILE") /data/market.duckdb && rm -f /data/market.duckdb.wal && ls -l /data"
  ETFINVEST_PUBLISH="$PUBLISH" $COMPOSE up -d web >/dev/null
  wait_health
fi

if [ "$SEED" = 1 ]; then
  say "灌数据（44 个指数 + 10Y 国债，容器需要能出网）"
  $COMPOSE run --rm seed
fi

say "完成：http://10.20.24.156:$PUBLISH"
$COMPOSE ps
