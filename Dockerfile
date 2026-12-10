# 单进程 all-in-one：FastAPI + 内嵌前端 + DuckDB 文件
# 前端构建产物 web/dist 已随仓库提交，镜像里不需要 Node。
# 如需从源码重建前端：本地 `cd web && npm run build` 后再构建镜像。
#
# 基础镜像可换：测试机（10.20.24.156）没有 Docker Hub 出口，但本地已有 python:3.13-slim；
# PyPI 也走阿里云镜像（构建机只有 mirrors.aliyun.com 可达）。
#
# 分层缓存策略（部署提速，210s -> ≤30s）：
#   依赖层 = pyproject.toml + 最小占位包 src/etfinvest/__init__.py，只有依赖集合
#           （pyproject.toml）变化才失效——~3 分钟的依赖下载只发生在依赖变更时；
#   代码层 = COPY src 后用 --no-deps 补装 etfinvest 本体，改业务代码只重建这一层，
#           秒级完成、零下载。
ARG BASE_IMAGE=python:3.13-slim
FROM ${BASE_IMAGE}

ARG PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/
ARG PIP_TRUSTED_HOST=mirrors.aliyun.com

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    ETFINVEST_HOME=/app \
    ETFINVEST_DATA=/data \
    ETFINVEST_STATIC=/app/web/dist \
    ETFINVEST_HOST=0.0.0.0 \
    ETFINVEST_PORT=8848

WORKDIR /app

# ---- 依赖层：只随 pyproject.toml 变化而失效 ----
# 占位包用仓库真实的 src/etfinvest/__init__.py（无第三方 import），让
# packages.find where=["src"] 可解析；后续 COPY src ./src 会原子覆盖它。
# 先显式装 setuptools/wheel：--no-build-isolation 需要环境内已有构建后端
# （Python 3.12+ 官方镜像的 pip 不再自带 setuptools，缺它必失败）。
COPY pyproject.toml ./
COPY src/etfinvest/__init__.py src/etfinvest/__init__.py
RUN set -eu; \
    if [ -n "${PIP_INDEX_URL}" ]; then \
        pip install --index-url "${PIP_INDEX_URL}" --trusted-host "${PIP_TRUSTED_HOST}" \
            setuptools wheel; \
        pip install --index-url "${PIP_INDEX_URL}" --trusted-host "${PIP_TRUSTED_HOST}" \
            --no-build-isolation .; \
    else \
        pip install setuptools wheel; \
        pip install --no-build-isolation .; \
    fi

# ---- 代码层：改 src/**/*.py 只重建这里（--no-deps 保证零下载、不触碰依赖）----
# VERSION 放代码层而非依赖层：随发版变化，放依赖层会让每次发版击穿依赖缓存
COPY VERSION ./
COPY src ./src
RUN set -eu; \
    if [ -n "${PIP_INDEX_URL}" ]; then \
        pip install --index-url "${PIP_INDEX_URL}" --trusted-host "${PIP_TRUSTED_HOST}" \
            --no-deps --no-build-isolation .; \
    else \
        pip install --no-deps --no-build-isolation .; \
    fi
# 注：pip 对本地目录形式的 requirement 即使同版本也会真实重装（Uninstalling -> installed）；
# 若未来 pip 行为变化导致同版本跳过，在命令中补 --force-reinstall（仍 --no-deps，零下载不受影响）。

# 当前提交由构建方注入（compose build args / --build-arg）；构建上下文里没有 .git，禁止跑 git 命令。
# 必须放在 pip 层之后：ENV 会改变后续层的缓存键，放前面会让每个提交都让依赖层失效，分层提速就没了。
ARG GIT_COMMIT=unknown
ENV GIT_COMMIT=${GIT_COMMIT}

COPY web/dist ./web/dist

# DuckDB 只允许单写进程，数据落在挂载卷上；镜像内预置目录并交给非 root 用户
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin etfinvest \
    && mkdir -p /data && chown -R etfinvest:etfinvest /data /app
USER etfinvest
VOLUME ["/data"]

EXPOSE 8848

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8848/api/health', timeout=4).status == 200 else 1)"

CMD ["python", "-m", "etfinvest", "serve", "--host", "0.0.0.0", "--port", "8848"]
