"""FastAPI 应用：API + 前端静态页同端口。"""
from __future__ import annotations

import os
import threading
import time
from typing import Any
from urllib.parse import unquote

import pandas as pd
from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from ..catalog import BUILTIN_INDICES, normalize_code
from ..config import Settings, read_version
from ..indicators import builtin as builtin_mod
from ..indicators import expr as ex
from ..service.series import SeriesService
from ..service.sync import SyncService
from ..store.db import Database


def _parse_bands(value: Any) -> int:
    """`bands` 兼容布尔与档数两种写法（老前端传 true，新前端传 3 / 5 / 0）。"""
    if isinstance(value, bool):
        return 3 if value else 0
    s = str(value if value is not None else "3").strip().lower()
    if s in {"", "false", "0", "none", "off"}:
        return 0
    if s in {"true", "3"}:
        return 3
    if s == "5":
        return 5
    return 3


class AppState:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.db = Database(settings.db_path)
        self.series = SeriesService(self.db)
        self.sync = SyncService(self.db, settings, series=self.series)
        self._jobs: dict[str, dict] = {}
        self._job_lock = threading.Lock()

    def spawn(self, job_id: str, fn, *args, **kwargs) -> None:
        with self._job_lock:
            self._jobs[job_id] = {"status": "running", "started": time.time()}

        def runner() -> None:
            try:
                result = fn(*args, **kwargs)
                with self._job_lock:
                    self._jobs[job_id] = {
                        "status": "done",
                        "started": self._jobs.get(job_id, {}).get("started", time.time()),
                        "finished": time.time(),
                        "result": result if isinstance(result, (dict, list)) else str(result),
                    }
            except Exception as e:  # noqa: BLE001
                with self._job_lock:
                    self._jobs[job_id] = {
                        "status": "error",
                        "finished": time.time(),
                        "error": str(e),
                    }

        threading.Thread(target=runner, daemon=True).start()

    def job(self, job_id: str) -> dict | None:
        with self._job_lock:
            return self._jobs.get(job_id)


def create_app(settings: Settings | None = None) -> FastAPI:
    from ..config import settings as default_settings

    st = settings or default_settings
    st.ensure_dirs()
    state = AppState(st)

    app = FastAPI(title="ETF 指数投资助手", version="0.1.0")
    app.state.ctx = state
    # 只放行本机来源：允许 "*" 会让任意网页 fetch 到本地服务（连同静态页兜底路由，
    # 等于把整台机器的文件读取权交给任何网站）。非回环 host 另行放行自己。
    extra_origins: list[str] = []
    if st.host not in {"127.0.0.1", "localhost", "::1"}:
        extra_origins = [f"http://{st.host}:{st.port}", f"https://{st.host}:{st.port}"]
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$",
        allow_origins=extra_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def ctx(request: Request) -> AppState:
        return request.app.state.ctx

    # ------------------------------------------------------------ 元信息
    @app.get("/api/health")
    def health(request: Request) -> dict:
        s = ctx(request)
        try:
            n = s.db.query("SELECT count(*) AS n FROM index_daily")["n"].iloc[0]
        except Exception:  # noqa: BLE001
            n = 0
        return {
            "ok": True,
            "db": str(s.settings.db_path),
            "daily_rows": int(n),
            "static": str(s.settings.static_dir) if s.settings.static_dir else None,
            "version": read_version(),
            "commit": (os.environ.get("GIT_COMMIT") or "").strip() or "unknown",
        }

    @app.get("/api/catalog")
    def catalog() -> dict:
        return {
            "variables": ex.VARIABLES,
            "functions": ex.FUNCTION_DOCS,
            "builtin_indicators": builtin_mod.BUILTIN_INDICATORS,
            "builtin_indices": [
                {"code": c, "name": n, "category": cat}
                for c, n, cat in BUILTIN_INDICES
            ],
            "window_units": ex.UNIT_DAYS,
        }

    # ------------------------------------------------------------ 指数库
    @app.get("/api/indices")
    def list_indices(request: Request, q: str | None = None) -> dict:
        s = ctx(request)
        return {"items": s.series.list_indices(q)}

    @app.post("/api/indices")
    def add_index(request: Request, payload: dict = Body(...)) -> dict:
        code = normalize_code(str(payload.get("code", "")))
        if not code:
            raise HTTPException(400, "缺少 code")
        s = ctx(request)
        res = s.sync.sync_index(code, raise_on_error=False)
        if res["status"] == "error":
            raise HTTPException(422, f"{code} 同步失败: {'; '.join(res['messages'])}")
        return res

    @app.get("/api/indices/{code}")
    def index_detail(request: Request, code: str) -> dict:
        s = ctx(request)
        try:
            _, meta = s.series.load_frame(normalize_code(code))
        except KeyError as e:
            raise HTTPException(404, str(e)) from e
        return meta

    @app.get("/api/indices/{code}/series")
    def index_series(
        request: Request,
        code: str,
        expressions: str = Query("pe", description="逗号分隔的指标表达式"),
        window: str = Query("10y", description="滚动窗口，如 10y / 5y / 3y / all"),
        start: str | None = None,
        end: str | None = None,
        bands: str = Query("3", description="分位带档数：3 / 5 / 0(关闭)"),
    ) -> dict:
        s = ctx(request)
        exprs = [e for e in (x.strip() for x in expressions.split(",")) if e]
        if not exprs:
            exprs = ["pe"]
        if len(exprs) > 6:
            raise HTTPException(400, "一次最多 6 个指标")
        try:
            return s.series.chart_payload(
                normalize_code(code),
                exprs,
                window=window,
                start=start,
                end=end,
                bands=_parse_bands(bands),
            )
        except KeyError as e:
            raise HTTPException(404, str(e)) from e
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    @app.get("/api/indices/{code}/overview")
    def index_overview(
        request: Request,
        code: str,
        metric: str = Query("pe", description="pe / pb / ps / dividend"),
        window: str = Query("5y"),
        range: str = Query("all", description="1y / 3y / 5y / 10y / all"),
    ) -> dict:
        s = ctx(request)
        try:
            return s.series.overview_payload(
                normalize_code(code), metric, window=window, range_key=range
            )
        except KeyError as e:
            raise HTTPException(404, str(e)) from e
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    @app.get("/api/indices/{code}/snapshot")
    def index_snapshot(
        request: Request,
        code: str,
        expressions: str = Query("pe"),
        as_of: str | None = None,
        window: str = Query("10y"),
    ) -> dict:
        s = ctx(request)
        exprs = [e for e in (x.strip() for x in expressions.split(",")) if e]
        try:
            return s.series.snapshot_at(normalize_code(code), exprs, as_of, window)
        except KeyError as e:
            raise HTTPException(404, str(e)) from e
        except ex.ExprError as e:
            raise HTTPException(400, str(e)) from e

    @app.get("/api/indices/{code}/percentile")
    def index_percentile(
        request: Request,
        code: str,
        expression: str = Query("pe"),
        as_of: str | None = None,
        window: str = Query("10y"),
    ) -> dict:
        s = ctx(request)
        try:
            return s.series.percentile_at(normalize_code(code), expression, as_of, window)
        except KeyError as e:
            raise HTTPException(404, str(e)) from e
        except ex.ExprError as e:
            raise HTTPException(400, str(e)) from e

    @app.get("/api/indices/{code}/constituents")
    def get_constituents(
        request: Request, code: str, limit: int | None = 10
    ) -> dict:
        return ctx(request).series.constituents(normalize_code(code), limit)

    # ------------------------------------------------------------ 自定义指标
    @app.get("/api/indicators")
    def list_indicators(request: Request) -> dict:
        s = ctx(request)
        rows = s.db.query(
            "SELECT id, name, expression, description, is_builtin, sort_order "
            "FROM indicator_def ORDER BY sort_order, name"
        )
        custom = rows.to_dict("records") if len(rows) else []
        return {
            "builtin": builtin_mod.BUILTIN_INDICATORS,
            "custom": custom,
        }

    @app.post("/api/indicators")
    def save_indicator(request: Request, payload: dict = Body(...)) -> dict:
        s = ctx(request)
        name = str(payload.get("name", "")).strip()
        expression = str(payload.get("expression", "")).strip()
        if not name or not expression:
            raise HTTPException(400, "name 与 expression 必填")
        # 用一条合成序列做语法 + 变量校验，不需要真实数据
        probe = pd.DataFrame(
            {col: [1.0, 2.0, 3.0, 4.0] for col in ex.VARIABLES},
            index=pd.date_range("2020-01-01", periods=4, freq="D"),
        )
        try:
            ex.evaluate(expression, probe)
        except ex.ExprError as e:
            raise HTTPException(400, str(e)) from e
        ind_id = str(payload.get("id") or f"custom_{int(time.time() * 1000)}")
        df = pd.DataFrame(
            [
                {
                    "id": ind_id,
                    "name": name,
                    "expression": expression,
                    "description": str(payload.get("description", ""))[:500],
                    "is_builtin": False,
                    "sort_order": int(payload.get("sort_order", 500)),
                    "created_at": pd.Timestamp.now(),
                }
            ]
        )
        s.db.upsert("indicator_def", df, ["id"])
        return {"id": ind_id, "saved": True}

    @app.delete("/api/indicators/{indicator_id}")
    def delete_indicator(request: Request, indicator_id: str) -> dict:
        s = ctx(request)
        s.db.conn.execute("DELETE FROM indicator_def WHERE id = ?", [indicator_id])
        return {"deleted": indicator_id}

    # ------------------------------------------------------------ 同步
    @app.post("/api/sync/index/{code}")
    def sync_index(request: Request, code: str, weights: bool = True, valuation: bool = True) -> dict:
        return ctx(request).sync.sync_index(
            normalize_code(code), with_weights=weights, with_valuation=valuation
        )

    @app.post("/api/sync/all")
    def sync_all(
        request: Request,
        codes: str | None = None,
        weights: bool = True,
        valuation: bool = True,
    ) -> dict:
        s = ctx(request)
        targets = (
            [normalize_code(c) for c in codes.split(",") if c.strip()]
            if codes
            else None
        )
        job_id = f"syncall-{int(time.time())}"
        s.spawn(
            job_id,
            s.sync.sync_many,
            targets,
            with_weights=weights,
            with_valuation=valuation,
        )
        return {"job_id": job_id, "status": "started"}

    @app.get("/api/sync/jobs/{job_id}")
    def sync_job(request: Request, job_id: str) -> dict:
        job = ctx(request).job(job_id)
        if not job:
            raise HTTPException(404, "job 不存在")
        return job

    @app.post("/api/sync/macro")
    def sync_macro(request: Request, months: int = 13) -> dict:
        return ctx(request).sync.sync_macro(months=months)

    @app.get("/api/sync/runs")
    def sync_runs(request: Request, limit: int = 50) -> dict:
        rows = ctx(request).db.query(
            "SELECT * FROM sync_run ORDER BY started_at DESC LIMIT ?", [limit]
        )
        for col in ("started_at", "finished_at"):
            if col in rows.columns:
                rows[col] = rows[col].astype(str)
        return {"items": rows.to_dict("records")}

    @app.get("/api/macro/bond-yield")
    def bond_yield(request: Request, start: str | None = None) -> dict:
        s = ctx(request)
        sql = "SELECT date, bond_yield_10y FROM macro_daily"
        params: list[Any] = []
        if start:
            sql += " WHERE date >= ?"
            params.append(start)
        sql += " ORDER BY date"
        rows = s.db.query(sql, params)
        if len(rows) == 0:
            return {"dates": [], "values": []}
        return {
            "dates": [pd.Timestamp(d).strftime("%Y-%m-%d") for d in rows["date"]],
            "values": [round(float(v), 4) for v in rows["bond_yield_10y"]],
        }

    # ------------------------------------------------------------ 静态页
    static_dir = st.static_dir
    if static_dir is not None:
        root = static_dir.resolve()
        app.mount(
            "/assets",
            StaticFiles(directory=str(root / "assets")),
            name="assets",
        )

        @app.get("/{full_path:path}")
        def spa(full_path: str):  # noqa: ANN202
            if full_path.startswith("api/"):
                raise HTTPException(404, "not found")
            # 反斜杠 / Windows 盘符路径（如 C:\Windows\win.ini、..\、未解码的 %5C）在 POSIX 上
            # 不算绝对路径，下面的 resolve() 比较挡不住，先显式拒绝。新版 starlette 会把 %5C
            # 解码成 \（Linux 下退化为静态目录内的普通文件名，SPA 兜底会错发 200），所以解码
            # 前后各查一次；旧版 ASGI 不反转义 scope["path"]，靠前一查兜住。
            if (
                "\\" in full_path
                or "\\" in unquote(full_path)
                or (len(full_path) >= 2 and full_path[1] == ":" and full_path[0].isalpha())
            ):
                raise HTTPException(404, "not found")
            # 只允许落在静态目录内：resolve() 之后再比较，挡住 ../ 与 C:\... 这类绝对路径
            target = (root / full_path).resolve() if full_path else root
            if target != root and not target.is_relative_to(root):
                raise HTTPException(404, "not found")
            if full_path and target.is_file():
                return FileResponse(str(target))
            return FileResponse(str(root / "index.html"))
    else:

        @app.get("/")
        def no_frontend() -> HTMLResponse:  # noqa: ANN202
            return HTMLResponse(
                "<h1>etfinvest API 已启动</h1>"
                "<p>前端还没构建。在 <code>web/</code> 目录执行 "
                "<code>npm install &amp;&amp; npm run build</code>，"
                "或开发时用 <code>npm run dev</code>（自动代理 /api）。</p>"
                "<p>API 文档：<a href='/docs'>/docs</a></p>"
            )

    return app


app = create_app()
