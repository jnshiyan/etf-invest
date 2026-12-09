"""序列服务：把库里三张表拼成一条「按日期对齐的分析帧」，并对外提供指标序列。

派生规则（重要，决定数据可信度）：
- PE：中证官网日频 PE_TTM 优先；缺失处用蛋卷周频 PE 按点位重锚
- PB：蛋卷只给周频 → PB_日 = PB_周锚 × close_日 / close_周锚
  （BPS 一个季度才变一次，周内估值变动全部来自价格，误差远小于直接用周频）
- 股息率：DY_日 = DY_周锚 × close_周锚 / close_日（价格涨，股息率降）
- ROE：由 PB/PE 派生（两者都已是同日口径，比单独重锚更稳）
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Iterable

import numpy as np
import pandas as pd

from ..store.db import Database
from ..indicators import expr as ex
from . import verdict as vd

FRAME_COLUMNS = [
    "open",
    "high",
    "low",
    "close",
    "volume",
    "pe",
    "pb",
    "ps",
    "dividend_yield",
    "dividend_yield_est",
    "roe",
    "bond_yield",
    "cons_count",
]

# 首屏口径：key -> (表达式, 显示名)
METRICS: dict[str, tuple[str, str]] = {
    "pe": ("pe", "PE_TTM"),
    "pb": ("pb", "PB"),
    "ps": ("ps", "PS"),
    "dividend": ("dividend_yield_est", "股息率(估算)"),
}

BAND_QUANTILES = {3: (0.3, 0.5, 0.7), 5: (0.2, 0.4, 0.5, 0.6, 0.8)}


def _trim_sparse_head(frame: pd.DataFrame, sample: int = 250, max_span_days: int = 500) -> pd.DataFrame:
    """砍掉指数「基日回补」留下的稀疏开头（如 1991~2012 只有零星几个点）。

    判据：连续 sample 行跨越的日历天数 <= max_span_days 才算进入正常交易日密度。
    """
    n = len(frame)
    if n <= sample + 1:
        return frame
    spans = (frame.index[sample:] - frame.index[:-sample]).days
    ok = np.where(spans <= max_span_days)[0]
    if len(ok) == 0:
        return frame
    start = ok[0]
    if start == 0:
        return frame
    return frame.iloc[start:]


def _nan_series(index: pd.Index) -> pd.Series:
    return pd.Series(np.nan, index=index, dtype="float64")


def _reanchor_by_price(
    daily: pd.DataFrame, weekly: pd.DataFrame, col: str, invert: bool = False
) -> pd.Series:
    """用周频锚点 + 日频点位比例，把估值序列细化到日频。"""
    if weekly is None or len(weekly) == 0 or col not in weekly.columns:
        return _nan_series(pd.DatetimeIndex(daily["date"]))
    w = weekly.dropna(subset=[col]).sort_values("date").copy()
    if len(w) == 0:
        return _nan_series(pd.DatetimeIndex(daily["date"]))
    closes = daily.set_index("date")["close"].sort_index()
    w["anchor_close"] = closes.reindex(pd.DatetimeIndex(w["date"]), method="ffill").to_numpy()
    left = daily[["date", "close"]].sort_values("date")
    merged = pd.merge_asof(
        left,
        w[["date", col, "anchor_close"]],
        on="date",
        direction="backward",
    )
    ratio = merged["close"] / merged["anchor_close"]
    if invert:
        ratio = 1.0 / ratio
    values = merged[col] * ratio
    return pd.Series(values.to_numpy(), index=pd.DatetimeIndex(merged["date"]))



def _window_label(window: str) -> str:
    """窗口参数给人看的中文写法（结论里的「近 5 年分位」要能对上控件）。"""
    w = (window or "all").strip().lower()
    if w in {"all", "max", ""}:
        return "成立以来"
    m = re.fullmatch(r"(\d+)([dwmy])", w)
    if not m:
        return w
    n, unit = int(m.group(1)), m.group(2)
    return f"{n} " + {"d": "天", "w": "周", "m": "个月", "y": "年"}[unit]


def _slim_pct(res: dict, window: str) -> dict:
    """分位结果只留前端要用的字段（cursor 上游已有，不必重复）。"""
    if not res.get("ok"):
        return {"ok": False, "error": res.get("error"), "window": window}
    return {
        "ok": True,
        "window": window,
        "percentile": round(float(res["percentile"]), 6),
        "value": round(float(res["value"]), 6),
        "date": res.get("date"),
        "window_start": res.get("window_start"),
        "window_days": res.get("window_days"),
    }


class SeriesService:
    def __init__(self, db: Database):
        self.db = db
        self._cache: dict[str, tuple[Any, pd.DataFrame, dict]] = {}

    # ------------------------------------------------------------ 数据帧
    def invalidate(self, code: str | None = None) -> None:
        if code is None:
            self._cache.clear()
        else:
            self._cache.pop(code.upper(), None)

    def _version(self, code: str) -> Any:
        row = self.db.query(
            "SELECT count(*) AS n, max(date) AS d FROM index_daily WHERE code = ?",
            [code],
        )
        if len(row) == 0:
            return None
        return (int(row["n"].iloc[0] or 0), str(row["d"].iloc[0]))

    def load_frame(self, code: str) -> tuple[pd.DataFrame, dict]:
        code = code.upper()
        version = self._version(code)
        cached = self._cache.get(code)
        if cached and cached[0] == version:
            return cached[1], cached[2]

        daily = self.db.query(
            """
            SELECT date, open, high, low, close, volume, pe_ttm, cons_count
            FROM index_daily WHERE code = ? ORDER BY date
            """,
            [code],
        )
        if len(daily) == 0:
            raise KeyError(f"没有 {code} 的行情数据，请先同步")
        daily["date"] = pd.to_datetime(daily["date"])
        daily = daily.sort_values("date").drop_duplicates(subset=["date"]).reset_index(drop=True)

        weekly = self.db.query(
            """
            SELECT date, pe, pb, ps, dividend_yield, roe
            FROM index_valuation_weekly WHERE code = ? ORDER BY date
            """,
            [code],
        )
        if len(weekly):
            weekly["date"] = pd.to_datetime(weekly["date"])

        frame = daily.set_index("date")
        frame.index.name = "date"
        frame = _trim_sparse_head(frame)

        # --- PB / PS / 股息率 / PE 派生
        pb_d = _reanchor_by_price(daily, weekly, "pb").reindex(frame.index)
        ps_d = _reanchor_by_price(daily, weekly, "ps").reindex(frame.index)
        dy_d = _reanchor_by_price(daily, weekly, "dividend_yield", invert=True).reindex(
            frame.index
        )
        pe_w = _reanchor_by_price(daily, weekly, "pe").reindex(frame.index)
        pe_official = frame["pe_ttm"].astype("float64")
        pe = pe_official.where(pe_official.notna(), pe_w)
        pe_official_any = bool(pe_official.notna().any())
        pe_weekly_any = bool(pe_w.notna().any())

        frame["pe"] = pe
        frame["pb"] = pb_d.astype("float64")
        frame["ps"] = ps_d.astype("float64")
        frame["dividend_yield"] = dy_d.astype("float64")
        # 股息率估算序列：蛋卷只给当前快照，按「每股分红不变」假设反推历史
        # 这是明确的模型假设（不是官方数据），故单独一个变量名 _est
        dy = frame["dividend_yield"]
        first_dy = dy.first_valid_index()
        if first_dy is not None and frame.loc[first_dy, "close"] > 0:
            dps = float(dy.loc[first_dy]) * float(frame.loc[first_dy, "close"])
            frame["dividend_yield_est"] = dps / frame["close"]
        else:
            frame["dividend_yield_est"] = np.nan
        roe = frame["pb"] / frame["pe"]
        if len(weekly) and "roe" in weekly.columns:
            roe_w = _reanchor_by_price(daily, weekly, "roe").reindex(frame.index)
            frame["roe"] = roe.where(roe.notna(), roe_w)
        else:
            frame["roe"] = roe
        frame = frame.drop(columns=["pe_ttm"], errors="ignore")

        # --- 宏观：10Y 国债（只做前向填充，不向后编造）
        macro = self.db.query(
            "SELECT date, bond_yield_10y FROM macro_daily ORDER BY date"
        )
        if len(macro):
            macro["date"] = pd.to_datetime(macro["date"])
            by = macro.set_index("date")["bond_yield_10y"].astype("float64")
            frame["bond_yield"] = by.reindex(frame.index, method="ffill")
        else:
            frame["bond_yield"] = np.nan

        for col in FRAME_COLUMNS:
            if col not in frame.columns:
                frame[col] = np.nan
        frame = frame[FRAME_COLUMNS].astype("float64", errors="ignore")

        meta = self._build_meta(code, frame, weekly, pe_official_any, pe_weekly_any)

        # 只缓存数据量合理的帧，避免内存滥用（本项目全量也就几十万行）
        if len(self._cache) > 32:
            self._cache.clear()
        self._cache[code] = (version, frame, meta)
        return frame, meta

    def _build_meta(
        self,
        code: str,
        frame: pd.DataFrame,
        weekly: pd.DataFrame,
        pe_official_any: bool = False,
        pe_weekly_any: bool = False,
    ) -> dict:
        info = self.db.query(
            "SELECT * FROM index_meta WHERE code = ?", [code]
        )
        row = info.iloc[0].to_dict() if len(info) else {}
        if not frame["pe"].notna().any():
            pe_src = "none"
        elif pe_official_any and pe_weekly_any:
            pe_src = "csindex_daily+danjuan_weekly_reanchored"
        elif pe_official_any:
            pe_src = "csindex_daily"
        else:
            pe_src = "danjuan_weekly_reanchored"
        pb_src = "danjuan_weekly_reanchored" if frame["pb"].notna().any() else "none"
        ps_src = "danjuan_weekly_reanchored" if frame["ps"].notna().any() else "none"
        # 估值序列（周频锚点）的最后一天：PB/股息率/ROE 都从这天往后就是按价格外推，
        # 必须把这一天暴露出去，否则用户会以为看到的是今天的估值。
        val_last = None
        if weekly is not None and len(weekly):
            val_cols = [c for c in ("pe", "pb", "ps", "dividend_yield", "roe") if c in weekly.columns]
            if val_cols:
                hit = weekly.dropna(subset=val_cols, how="all")
                if len(hit):
                    val_last = pd.Timestamp(hit["date"].max())
        last_trade = pd.Timestamp(frame.index.max())
        meta = {
            "code": code,
            "name": row.get("name") or code,
            "name_all": row.get("name_all"),
            "market": row.get("market"),
            "category": row.get("category"),
            "first_date": str(frame.index.min().date()),
            "last_date": str(frame.index.max().date()),
            "rows": int(len(frame)),
            "pe_source": pe_src,
            "pb_source": pb_src,
            "ps_source": ps_src,
            "has_pe": bool(frame["pe"].notna().any()),
            "has_pb": bool(frame["pb"].notna().any()),
            "has_ps": bool(frame["ps"].notna().any()),
            "has_dividend_yield": bool(frame["dividend_yield"].notna().any()),
            "has_dividend_yield_est": bool(frame["dividend_yield_est"].notna().any()),
            "has_roe": bool(frame["roe"].notna().any()),
            "dividend_yield_points": int(frame["dividend_yield"].notna().sum()),
            "valuation_last_date": val_last.strftime("%Y-%m-%d") if val_last is not None else None,
            "valuation_stale_days": (
                int((last_trade - val_last).days) if val_last is not None else None
            ),
            "coverage": {
                col: round(float(frame[col].notna().mean()), 4)
                for col in ("open", "high", "low", "close", "volume", "pe", "pb", "ps")
            },
            "bond_yield_from": (
                str(frame["bond_yield"].first_valid_index().date())
                if frame["bond_yield"].notna().any()
                else None
            ),
        }
        return meta

    # ------------------------------------------------------------ 指标序列
    def indicator_series(
        self,
        frame: pd.DataFrame,
        expression: str,
        *,
        window: str = "10y",
        bands: int = 3,
    ) -> dict:
        values = ex.evaluate(expression, frame)
        out: dict[str, Any] = {"expression": expression}
        out["values"] = values
        if bands:
            rows = ex.window_to_rows(window) or len(values)
            # min_periods 别给 2：样本只有两三个时算出来的分位会把「起点」画成一排竖线，
            # 图看着像有数据其实是在编。给 30 个交易日，达不到就不画。
            floor = min(30, max(2, (rows or len(values)) // 10))
            for q in BAND_QUANTILES.get(int(bands), BAND_QUANTILES[3]):
                key = f"p{int(round(q * 100))}"
                out[key] = values.rolling(rows, min_periods=floor).quantile(q)
            if "p50" not in out:
                out["p50"] = values.rolling(rows, min_periods=floor).median()
        return out

    # ------------------------------------------------------------ 变量可用性
    @staticmethod
    def missing_variables(expression: str, frame: pd.DataFrame) -> list[str]:
        return [
            v
            for v in ex.VARIABLES
            if re.search(rf"(?<![A-Za-z0-9_]){v}(?![A-Za-z0-9_])", expression)
            and not frame[v].notna().any()
        ]

    @staticmethod
    def first_available(expression: str, frame: pd.DataFrame):
        """该表达式所用变量都非空的最早日期（用于解释「这个时点还没数据」）。"""
        used = [
            v
            for v in ex.VARIABLES
            if re.search(rf"(?<![A-Za-z0-9_]){v}(?![A-Za-z0-9_])", expression)
        ]
        if not used:
            return None
        sub = frame[used].dropna()
        if len(sub) == 0:
            return None
        return pd.Timestamp(sub.index[0]).strftime("%Y-%m-%d")

    # ------------------------------------------------------------ 对外
    def chart_payload(
        self,
        code: str,
        expressions: Iterable[str],
        *,
        window: str = "10y",
        start: str | None = None,
        end: str | None = None,
        with_bands: bool = True,
        bands: int | None = None,
        max_points: int = 20000,
    ) -> dict:
        band_count = (3 if with_bands else 0) if bands is None else int(bands)
        frame, meta = self.load_frame(code)
        # 先校验窗口写法（避免每个指标各自报错，用户看不清根因）
        try:
            ex.window_to_rows(window)
        except ex.ExprError as e:
            raise ValueError(f"窗口参数无效: {e}") from e
        full_index = frame.index
        lo = pd.Timestamp(start) if start else full_index.min()
        hi = pd.Timestamp(end) if end else full_index.max()
        mask = (full_index >= lo) & (full_index <= hi)
        if not mask.any():
            raise ValueError("区间内没有数据")
        sliced = frame.loc[mask]

        # 抽样点太多时前端会卡：超过 max_points 时按等间隔抽稀（保留原始值）
        step = max(1, int(np.ceil(len(sliced) / max_points)))
        keep = np.zeros(len(sliced), dtype=bool)
        keep[::step] = True
        keep[-1] = True

        def pack(series: pd.Series) -> list:
            arr = series.to_numpy(dtype="float64")[keep]
            return [None if np.isnan(v) else round(float(v), 6) for v in arr]

        dates = [d.strftime("%Y-%m-%d") for d in sliced.index[keep]]

        indicators = []
        for expr in expressions:
            try:
                res = self.indicator_series(
                    frame, expr, window=window, bands=band_count
                )
            except ex.ExprError as e:
                indicators.append({"expression": expr, "error": str(e)})
                continue
            item: dict[str, Any] = {
                "expression": expr,
                "values": pack(res["values"].loc[sliced.index]),
            }
            for key in ("p20", "p30", "p40", "p50", "p60", "p70", "p80"):
                if key in res:
                    item[key] = pack(res[key].loc[sliced.index])
            last_valid = res["values"].dropna()
            if len(last_valid):
                item["last_value"] = round(float(last_valid.iloc[-1]), 6)
                item["last_date"] = last_valid.index[-1].strftime("%Y-%m-%d")
            indicators.append(item)

        return {
            "meta": meta,
            "window": window,
            "step": step,
            "dates": dates,
            "price": {
                "close": pack(sliced["close"]),
                "open": pack(sliced["open"]),
                "high": pack(sliced["high"]),
                "low": pack(sliced["low"]),
                "volume": pack(sliced["volume"]),
            },
            "indicators": indicators,
        }

    # ------------------------------------------------------------ 首屏一屏一请求
    def overview_payload(
        self,
        code: str,
        metric: str = "pe",
        *,
        window: str = "5y",
        range_key: str = "all",
        max_points: int = 20000,
    ) -> dict:
        """首屏所需的一切：当前值、两个百分位、五档分区、三个结论、曲线。

        一屏一个请求，前端不必先拿 meta 再逐个问分位；口径映射留在后端，
        避免前端自己拼表达式导致和接口文档对不上。
        """
        key = (metric or "pe").strip().lower()
        if key not in METRICS:
            raise ValueError(f"未知口径: {metric}（可选 {', '.join(METRICS)}）")
        expression, label = METRICS[key]
        try:
            ex.window_to_rows(window)
        except ex.ExprError as e:
            raise ValueError(f"窗口参数无效: {e}") from e

        frame, meta = self.load_frame(code)
        missing = self.missing_variables(expression, frame)
        if missing:
            return {
                "ok": False,
                "metric": key,
                "label": label,
                "code": code,
                "error": f"该指数缺少 {' / '.join(missing)} 数据",
                "meta": meta,
            }

        values = ex.evaluate(expression, frame)
        last_ts = values.dropna()
        if not len(last_ts):
            return {
                "ok": False,
                "metric": key,
                "label": label,
                "code": code,
                "error": f"{label} 没有可用数据（该指数未覆盖此口径）",
                "meta": meta,
            }
        as_of = last_ts.index[-1]

        # 分区：五档（p20/p40/p50/p60/p80），窗口跟随前端选择的窗口
        rows = ex.window_to_rows(window)
        zones: dict[str, pd.Series] = {}
        zone_floor = min(30, max(2, (rows or len(values)) // 10))
        for q in BAND_QUANTILES[5]:
            zones[f"p{int(round(q * 100))}"] = values.rolling(
                rows or len(values), min_periods=zone_floor
            ).quantile(q)

        pct_window = ex.percentile_at(values, as_of, rows)
        pct_all = ex.percentile_at(values, as_of, None)

        # 曲线：区间切片 + 抽稀（与 chart_payload 同一套规则）
        lo_rows = {"1y": 365, "3y": 1095, "5y": 1825, "10y": 3650}.get(range_key)
        full_index = frame.index
        lo = full_index.max() - pd.Timedelta(days=lo_rows) if lo_rows else full_index.min()
        # 指标自己有数据的起点：PE 只有近两年的指数（如中证A500）不该让 90% 的画面空着
        first_valid = values.first_valid_index()
        if first_valid is not None and pd.Timestamp(first_valid) > lo:
            lo = max(lo, full_index[full_index.searchsorted(pd.Timestamp(first_valid)) - 1]
                     if full_index.searchsorted(pd.Timestamp(first_valid)) > 0
                     else full_index[0])
        mask = full_index >= lo
        keep = np.zeros(int(mask.sum()), dtype=bool)
        sub_index = full_index[mask]
        step = max(1, int(np.ceil(len(sub_index) / max_points)))
        keep[::step] = True
        keep[-1] = True
        sliced = sub_index[keep]

        def pack(series: pd.Series) -> list:
            arr = series.reindex(sliced).to_numpy(dtype="float64")
            return [None if np.isnan(v) else round(float(v), 6) for v in arr]

        verdicts = vd.build_verdicts(
            frame,
            pct_window.get("percentile") if pct_window.get("ok") else None,
            _window_label(window),
        )

        return {
            "ok": True,
            "code": code,
            "metric": key,
            "label": label,
            "expression": expression,
            "window": window,
            "range": range_key,
            "step": step,
            "value": round(float(last_ts.iloc[-1]), 6),
            "last_date": pd.Timestamp(as_of).strftime("%Y-%m-%d"),
            "stale_days": meta.get("valuation_stale_days"),
            "valuation_last_date": meta.get("valuation_last_date"),
            "percentiles": {
                "window": _slim_pct(pct_window, window),
                "all": _slim_pct(pct_all, "all"),
            },
            "zones": {k: pack(v) for k, v in zones.items()},
            "dates": [d.strftime("%Y-%m-%d") for d in sliced],
            "values": pack(values),
            "price": {
                "close": pack(frame["close"]),
                "volume": pack(frame["volume"]),
            },
            "verdicts": verdicts,
            "meta": meta,
        }

    def percentile_at(
        self,
        code: str,
        expression: str,
        as_of: str | None = None,
        window: str = "10y",
    ) -> dict:
        frame, meta = self.load_frame(code)
        missing = self.missing_variables(expression, frame)
        if missing:
            return {
                "ok": False,
                "error": f"该指数缺少 {' / '.join(missing)} 数据",
                "code": code,
                "expression": expression,
                "window": window,
            }
        series = ex.evaluate(expression, frame)
        as_of_ts = pd.Timestamp(as_of) if as_of else frame.index.max()
        res = ex.percentile_at(series, as_of_ts, ex.window_to_rows(window))
        if not res.get("ok"):
            first = self.first_available(expression, frame)
            if first:
                res["error"] = f"{res.get('error')}（该指标自 {first} 起有数据）"
        res.update({"code": code, "expression": expression, "window": window})
        return res

    def snapshot_at(
        self,
        code: str,
        expressions: Iterable[str],
        as_of: str | None = None,
        window: str = "10y",
    ) -> dict:
        """一次算多个指标在某时点的值 + 滚动分位（详情页右侧卡片）。"""
        frame, meta = self.load_frame(code)
        as_of_ts = pd.Timestamp(as_of) if as_of else frame.index.max()
        rows = []
        for expr in expressions:
            item: dict[str, Any] = {"expression": expr}
            missing = self.missing_variables(expr, frame)
            if missing:
                item["ok"] = False
                item["error"] = f"该指数缺少 {' / '.join(missing)} 数据"
                rows.append(item)
                continue
            try:
                series = ex.evaluate(expr, frame)
            except ex.ExprError as e:
                item["error"] = str(e)
                rows.append(item)
                continue
            item.update(ex.percentile_at(series, as_of_ts, ex.window_to_rows(window)))
            if not item.get("ok"):
                first = self.first_available(expr, frame)
                if first:
                    item["error"] = f"{item.get('error')}（该指标自 {first} 起有数据）"
            rows.append(item)
        return {
            "code": code,
            "as_of": as_of_ts.strftime("%Y-%m-%d"),
            "window": window,
            "meta": meta,
            "indicators": rows,
        }

    # ------------------------------------------------------------ 成分股
    def constituents(self, code: str, limit: int | None = 10) -> dict:
        rows = self.db.query(
            """
            SELECT as_of, stock_code, stock_name, exchange, weight
            FROM index_constituent
            WHERE code = ?
            ORDER BY as_of DESC, weight DESC
            """,
            [code.upper()],
        )
        if len(rows) == 0:
            return {"code": code, "as_of": None, "items": [], "count": 0}
        latest = rows["as_of"].iloc[0]
        latest_rows = rows[rows["as_of"] == latest].sort_values(
            "weight", ascending=False
        )
        items = latest_rows.head(limit) if limit else latest_rows
        return {
            "code": code,
            "as_of": str(pd.Timestamp(latest).date()),
            "count": int(len(latest_rows)),
            "items": [
                {
                    "stock_code": r.stock_code,
                    "stock_name": r.stock_name,
                    "exchange": r.exchange,
                    "weight": round(float(r.weight), 4),
                }
                for r in items.itertuples()
            ],
        }

    # ------------------------------------------------------------ 指数库
    def list_indices(self, q: str | None = None) -> list[dict]:
        sql = """
            SELECT m.code, m.name, m.category, m.market, m.has_pe, m.has_pb,
                   m.has_constituents, m.first_date, m.last_date,
                   d.close AS last_close, d.pe_ttm AS last_pe, d.date AS last_date_quote
            FROM index_meta m
            LEFT JOIN index_daily d
              ON d.code = m.code
             AND d.date = (SELECT max(date) FROM index_daily WHERE code = m.code)
            ORDER BY m.category, m.code
        """
        df = self.db.query(sql)
        if q:
            needle = q.strip()
            df = df[
                df["code"].str.contains(needle, case=False, na=False)
                | df["name"].str.contains(needle, case=False, na=False)
            ]
        out = []
        for r in df.itertuples():
            out.append(
                {
                    "code": r.code,
                    "name": r.name,
                    "category": r.category,
                    "market": r.market,
                    "has_pe": bool(r.has_pe),
                    "has_pb": bool(r.has_pb),
                    "has_constituents": bool(r.has_constituents),
                    "first_date": str(r.first_date)[:10] if r.first_date else None,
                    "last_date": str(r.last_date)[:10] if r.last_date else None,
                    "last_close": None if pd.isna(r.last_close) else float(r.last_close),
                    "last_pe": None if pd.isna(r.last_pe) else float(r.last_pe),
                }
            )
        return out
