#!/usr/bin/env bash
# 前端构建。离线环境（156 / 平台沙箱）没有 npm registry 出口：
# 仓库里带了 Linux x64 版依赖包 web/node_modules-linux.tgz，解压即可构建，不需要联网。
#
#   ./scripts/build-web.sh          # 构建到 web/dist
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -d web/node_modules ]; then
  if [ -f web/node_modules-linux.tgz ]; then
    echo "==> 解压离线依赖 web/node_modules-linux.tgz"
    tar xzf web/node_modules-linux.tgz -C web/
  else
    echo "缺少 web/node_modules，且没有离线包。有网的机器上执行：(cd web && npm install)" >&2
    exit 1
  fi
fi

cd web
npx vite build
echo "==> 完成：web/dist（记得一起提交，镜像直接用这个产物）"
