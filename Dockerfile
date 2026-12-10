# 单进程 all-in-one：FastAPI + 内嵌前端 + DuckDB 文件
# 前端构建产物 web/dist 已随仓库提交，镜像里不需要 Node。
# 如需从源码重建前端：本地 `cd web && npm run build` 后再构建镜像。
#
# 基础镜像可换：测试机（10.20.24.156）没有 Docker Hub 出口，但本地已有 python:3.13-slim；
# PyPI 也走阿里云镜像（构建机只有 mirrors.aliyun.com 可达）。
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

# 当前提交由构建方注入（compose build args / --build-arg）；构建上下文里没有 .git，禁止跑 git 命令
ARG GIT_COMMIT=unknown
ENV GIT_COMMIT=${GIT_COMMIT}

WORKDIR /app

COPY pyproject.toml ./
COPY VERSION ./
COPY src ./src
RUN set -eu; \
    if [ -n "${PIP_INDEX_URL}" ]; then \
        pip install --index-url "${PIP_INDEX_URL}" --trusted-host "${PIP_TRUSTED_HOST}" .; \
    else \
        pip install .; \
    fi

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
