# 单进程 all-in-one：FastAPI + 内嵌前端 + DuckDB 文件
# 前端构建产物 web/dist 已随仓库提交，镜像里不需要 Node。
# 如需从源码重建前端：本地 `cd web && npm run build` 后再构建镜像。
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    ETFINVEST_HOME=/app \
    ETFINVEST_DATA=/data \
    ETFINVEST_STATIC=/app/web/dist \
    ETFINVEST_HOST=0.0.0.0 \
    ETFINVEST_PORT=8848

WORKDIR /app

COPY pyproject.toml ./
COPY src ./src
RUN pip install .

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
