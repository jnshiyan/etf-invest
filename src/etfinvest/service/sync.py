"""采集编排：把 providers 拉回来的数据落库，并写采集日志。"""
from __future__ import annotations

import datetime as dt
import uuid
from typing import Iterable

import numpy as np
import pandas as pd

from ..catalog import BUILTIN_INDICES, guess_market, normalize_code, to_danjuan_code
from ..config import Settings
from ..providers import HttpClient
from ..providers import chinamoney, csindex, danjuan, sina
from ..store.db import Database


def _new_run_id() -> str:
    return f"{dt.datetime.now():%Y%m%d%H%M%S}-{uuid.uuid4().hex[:6]}"


def _safe_int(value) -> int:
    try:
        if value is None or pd.isna(value):
            return 0
        return int(value)
    except (TypeError, ValueError):
        return 0


class SyncService:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        http: HttpClient | None = None,
        series=None,
    ):
        self.db = db
        self.settings = settings
        self.http = http or HttpClient(timeout=settings.http_timeout)
        self.series = series

    # ------------------------------------------------------------ 指数
    def sync_index(
        self,
        code: str,
        *,
        start: str = "19910101",
        with_weights: bool = True,
        with_valuation: bool = True,
        raise_on_error: bool = False,
    ) -> dict:
        code = normalize_code(code)
        run_id = _new_run_id()
        started = dt.datetime.now()
        messages: list[str] = []
        rows_total = 0
        ok_perf = False
        used_fallback = False

        # ---- 1) 日线 + 官方 PE
        meta: dict = {}
        try:
            daily, meta = csindex.fetch_perf(self.http, code, start=start)
            rows_total += self.db.upsert(
                "index_daily", daily, ["code", "date"]
            )
            ok_perf = True
            messages.append(f"日线 {len(daily)} 行 ({daily['date'].min():%Y-%m-%d}~{daily['date'].max():%Y-%m-%d})")
        except Exception as e:  # noqa: BLE001
            messages.append(f"中证日线失败: {e}")
            # 官方源没有的指数（多为深证系）：用新浪兜底，但只有近 4 年
            try:
                daily = sina.fetch_daily(self.http, code)
                rows_total += self.db.upsert("index_daily", daily, ["code", "date"])
                ok_perf = True
                messages.append(
                    f"新浪兜底 {len(daily)} 行 ({daily['date'].min():%Y-%m-%d}~{daily['date'].max():%Y-%m-%d})，仅有近年数据"
                )
                meta = {"name": None, "name_all": None}
                used_fallback = True
            except Exception as e2:  # noqa: BLE001
                messages.append(f"新浪兜底也失败: {e2}")

        # ---- 2) 成分股 + 权重
        has_cons = False
        if with_weights:
            try:
                w = csindex.fetch_weights(self.http, code)
                rows_total += self.db.upsert(
                    "index_constituent",
                    w[["code", "as_of", "stock_code", "stock_name", "exchange", "weight"]],
                    ["code", "as_of", "stock_code"],
                )
                has_cons = True
                messages.append(f"成分股 {len(w)} 只 (截至 {w['as_of'].max():%Y-%m-%d})")
            except Exception as e:  # noqa: BLE001
                messages.append(f"成分股权重失败: {e}")

        # ---- 3) 蛋卷周频估值 + 快照
        has_pb = False
        has_pe_weekly = False
        if with_valuation:
            dj_code = to_danjuan_code(code)
            frames: list[pd.DataFrame] = []
            for kind, fetcher in (
                ("pe", danjuan.fetch_pe_weekly),
                ("pb", danjuan.fetch_pb_weekly),
                ("roe", danjuan.fetch_roe_weekly),
            ):
                try:
                    part = fetcher(self.http, dj_code)
                    part = part.rename(columns={kind: kind})
                    part["source_detail"] = "history"
                    frames.append(part)
                    if kind == "pb":
                        has_pb = True
                    else:
                        has_pe_weekly = True
                except Exception as e:  # noqa: BLE001
                    messages.append(f"蛋卷 {kind} 历史失败: {e}")
            try:
                detail = danjuan.fetch_detail(self.http, dj_code)
                snap_date = pd.to_datetime(detail.get("ts"), unit="ms").normalize()
                snap = pd.DataFrame(
                    [
                        {
                            "date": snap_date,
                            "pe": pd.to_numeric(detail.get("pe"), errors="coerce"),
                            "pb": pd.to_numeric(detail.get("pb"), errors="coerce"),
                            "dividend_yield": pd.to_numeric(detail.get("yeild"), errors="coerce"),
                            "roe": pd.to_numeric(detail.get("roe"), errors="coerce"),
                            "ps": pd.to_numeric(detail.get("ps"), errors="coerce"),
                            "source_detail": "snapshot",
                        }
                    ]
                )
                frames.append(snap)
                if not pd.isna(snap["pb"].iloc[0]):
                    has_pb = True
            except Exception as e:  # noqa: BLE001
                messages.append(f"蛋卷快照失败: {e}")

            if frames:
                # 同一天的多个来源按列合并（缺失列自动补齐，后到的非空值优先）
                merged = (
                    pd.concat(frames, ignore_index=True)
                    .sort_values("date")
                    .groupby("date", as_index=False)
                    .last()
                )
                merged["date"] = pd.to_datetime(merged["date"])
                for col in ("pe", "pb", "ps", "dividend_yield", "roe"):
                    if col not in merged.columns:
                        merged[col] = np.nan
                if "source_detail" not in merged.columns:
                    merged["source_detail"] = np.nan
                merged["code"] = code
                merged["source"] = "danjuan"
                cols = [
                    "code",
                    "date",
                    "pe",
                    "pb",
                    "ps",
                    "dividend_yield",
                    "roe",
                    "source",
                    "source_detail",
                ]
                rows_total += self.db.upsert(
                    "index_valuation_weekly", merged[cols], ["code", "date"]
                )
                messages.append(f"周频估值 {len(merged)} 点")

        # ---- 4) 元数据
        if ok_perf:
            self._upsert_meta(
                code,
                meta=meta,
                has_pe_weekly=has_pe_weekly or has_pb,
                has_pb=has_pb,
                has_cons=has_cons,
                note="仅近年数据（中证官网无此指数，新浪兜底）" if used_fallback else None,
            )

        if self.series is not None:
            self.series.invalidate(code)

        status = "ok" if ok_perf else "error"
        if ok_perf and any("失败" in m for m in messages):
            status = "partial"
        self.db.log_sync(
            run_id,
            kind="index",
            target=code,
            status=status,
            rows=rows_total,
            message="; ".join(messages),
            started_at=started,
            finished_at=dt.datetime.now(),
        )
        result = {
            "code": code,
            "status": status,
            "rows": rows_total,
            "messages": messages,
            "run_id": run_id,
        }
        if raise_on_error and not ok_perf:
            raise RuntimeError(f"{code} 同步失败: {'; '.join(messages)}")
        return result

    def _upsert_meta(
        self,
        code: str,
        *,
        meta: dict,
        has_pe_weekly: bool,
        has_pb: bool,
        has_cons: bool,
        note: str | None = None,
    ) -> None:
        rng = self.db.query(
            "SELECT min(date) AS f, max(date) AS l, "
            "sum(CASE WHEN pe_ttm IS NOT NULL THEN 1 ELSE 0 END) AS pe_rows "
            "FROM index_daily WHERE code = ?",
            [code],
        )
        first = rng["f"].iloc[0] if len(rng) else None
        last = rng["l"].iloc[0] if len(rng) else None
        pe_rows = _safe_int(rng["pe_rows"].iloc[0]) if len(rng) else 0
        pb_q = self.db.query(
            "SELECT sum(CASE WHEN pb IS NOT NULL THEN 1 ELSE 0 END) AS n "
            "FROM index_valuation_weekly WHERE code = ?",
            [code],
        )
        pb_rows = _safe_int(pb_q["n"].iloc[0]) if len(pb_q) else 0
        prev = self.db.query("SELECT * FROM index_meta WHERE code = ?", [code])
        prev_row = prev.iloc[0].to_dict() if len(prev) else {}
        category = prev_row.get("category")
        if not category:
            category = dict((c, cat) for c, _, cat in BUILTIN_INDICES).get(code, "其他")
        builtin_names = {c: n for c, n, _ in BUILTIN_INDICES}
        name = meta.get("name") or prev_row.get("name") or builtin_names.get(code) or code
        df = pd.DataFrame(
            [
                {
                    "code": code,
                    "name": name,
                    "name_all": meta.get("name_all") or prev_row.get("name_all"),
                    "market": guess_market(code),
                    "category": category,
                    "danjuan_code": to_danjuan_code(code),
                    "has_pe": bool(pe_rows > 0 or has_pe_weekly),
                    "has_pb": bool(pb_rows > 0 or has_pb),
                    "has_constituents": bool(has_cons or prev_row.get("has_constituents") or False),
                    "first_date": first,
                    "last_date": last,
                    "note": note or prev_row.get("note"),
                    "updated_at": dt.datetime.now(),
                }
            ]
        )
        self.db.upsert("index_meta", df, ["code"])

    # ------------------------------------------------------------ 宏观
    def sync_macro(self, *, months: int = 13, end: dt.date | None = None) -> dict:
        run_id = _new_run_id()
        started = dt.datetime.now()
        end = end or dt.date.today()
        start = (end.replace(day=1) - dt.timedelta(days=31 * months)).replace(day=1)
        try:
            df, errors = chinamoney.fetch_yield_history(self.http, start, end)
            rows = self.db.upsert("macro_daily", df, ["date"]) if len(df) else 0
            msg = f"{start}~{end} 共 {len(df)} 天"
            if errors:
                msg += f"; 失败 {len(errors)} 个月: {errors[0]}"
            status = "ok" if len(df) else "error"
        except Exception as e:  # noqa: BLE001
            rows, status, msg = 0, "error", str(e)
        if self.series is not None:
            self.series.invalidate()
        self.db.log_sync(
            run_id,
            kind="macro",
            target="bond_yield_10y",
            status=status,
            rows=rows,
            message=msg,
            started_at=started,
            finished_at=dt.datetime.now(),
        )
        return {"status": status, "rows": rows, "message": msg, "run_id": run_id}

    def import_macro_csv(self, path: str) -> dict:
        """手工导入 10Y 国债收益率（date,value）。源站被限流时的逃生通道。"""
        run_id = _new_run_id()
        started = dt.datetime.now()
        try:
            raw = pd.read_csv(path)
            cols = {c.strip().lower(): c for c in raw.columns}
            date_col = next(
                (cols[k] for k in ("date", "日期", "trade_date") if k in cols), raw.columns[0]
            )
            val_col = next(
                (
                    cols[k]
                    for k in ("value", "yield", "bond_yield_10y", "收益率", "10y")
                    if k in cols
                ),
                raw.columns[1] if len(raw.columns) > 1 else raw.columns[0],
            )
            df = pd.DataFrame(
                {
                    "date": pd.to_datetime(raw[date_col].astype(str).str.replace("/", "-"), errors="coerce"),
                    "bond_yield_10y": pd.to_numeric(raw[val_col], errors="coerce"),
                }
            ).dropna()
            # 兼容「5」这种百分数写法：>1 的按百分比折算
            df.loc[df["bond_yield_10y"] > 1, "bond_yield_10y"] = (
                df.loc[df["bond_yield_10y"] > 1, "bond_yield_10y"] / 100.0
            )
            df["source"] = "csv"
            rows = self.db.upsert("macro_daily", df, ["date"]) if len(df) else 0
            status = "ok" if rows else "error"
            msg = f"{path}: {rows} 行 ({df['date'].min()} ~ {df['date'].max()})" if rows else f"{path}: 没有解析出有效行"
        except Exception as e:  # noqa: BLE001
            rows, status, msg = 0, "error", f"{path}: {e}"
        if self.series is not None:
            self.series.invalidate()
        self.db.log_sync(
            run_id,
            kind="macro",
            target="bond_yield_10y(csv)",
            status=status,
            rows=rows,
            message=msg,
            started_at=started,
            finished_at=dt.datetime.now(),
        )
        return {"status": status, "rows": rows, "message": msg, "run_id": run_id}

    # ------------------------------------------------------------ 批量
    def sync_many(
        self,
        codes: Iterable[str] | None = None,
        *,
        with_weights: bool = True,
        with_valuation: bool = True,
        progress=None,
    ) -> list[dict]:
        targets = [normalize_code(c) for c in (codes or [c for c, _, _ in BUILTIN_INDICES])]
        results = []
        for i, code in enumerate(targets, 1):
            res = self.sync_index(
                code, with_weights=with_weights, with_valuation=with_valuation
            )
            results.append(res)
            if progress:
                progress(i, len(targets), res)
        return results

    # ------------------------------------------------------------ 兜底补最新
    def patch_latest_from_sina(self, code: str) -> dict:
        code = normalize_code(code)
        df = sina.fetch_daily(self.http, code)
        # 只补库里缺失的日期，不覆盖官方数据
        existing = self.db.query(
            "SELECT max(date) AS d FROM index_daily WHERE code = ?", [code]
        )
        if len(existing) and existing["d"].iloc[0] is not None:
            df = df[df["date"] > pd.Timestamp(existing["d"].iloc[0])]
        if len(df) == 0:
            return {"code": code, "rows": 0, "message": "无需补充"}
        df = df[
            [
                "code",
                "date",
                "open",
                "high",
                "low",
                "close",
                "volume",
                "amount",
                "pe_ttm",
                "cons_count",
                "source",
            ]
        ]
        rows = self.db.upsert("index_daily", df, ["code", "date"])
        if self.series is not None:
            self.series.invalidate(code)
        return {"code": code, "rows": rows, "message": f"补 {rows} 行"}
