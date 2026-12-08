"""中国货币网：10Y 国债到期收益率（国债收益率曲线）。

限制（实测）：单次只能查 1 个月，且频发 403 —— 必须限速（~1.2s/请求）。
因此这里按「月」翻页，带上限与失败即止，宁可留缺口也不硬闯。
"""
from __future__ import annotations

import datetime as dt
import time

import pandas as pd

from .http import HttpClient, HttpError

HIS_URL = "https://www.chinamoney.com.cn/ags/ms/cm-u-bk-currency/ClsYldCurvHis"
REFERER = (
    "https://www.chinamoney.com.cn/chinese/bkcurvclosedyhis/"
    "?bondType=CYCC000&reference=1"
)


def _month_ranges(start: dt.date, end: dt.date) -> list[tuple[dt.date, dt.date]]:
    out: list[tuple[dt.date, dt.date]] = []
    cur = start
    while cur <= end:
        if cur.month == 12:
            nxt = dt.date(cur.year + 1, 1, 1)
        else:
            nxt = dt.date(cur.year, cur.month + 1, 1)
        out.append((cur, min(nxt - dt.timedelta(days=1), end)))
        cur = nxt
    return out


def fetch_yield_month(
    http: HttpClient, start: dt.date, end: dt.date, term: str = "10"
) -> pd.DataFrame:
    payload = http.get_json(
        HIS_URL,
        params={
            "lang": "CN",
            "reference": "1,2,3",
            "bondType": "CYCC000",
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
            "termId": term,
            "pageNum": "1",
            "pageSize": "500",
        },
        headers={"Referer": REFERER, "X-Requested-With": "XMLHttpRequest"},
    )
    records = payload.get("records") or []
    rows = [
        {
            "date": pd.to_datetime(r["newDateValueCN"], errors="coerce"),
            "bond_yield_10y": pd.to_numeric(r.get("maturityYieldStr"), errors="coerce"),
        }
        for r in records
        if str(r.get("yearTermStr")) == str(term)
    ]
    if not rows:
        return pd.DataFrame(columns=["date", "bond_yield_10y", "source"])
    df = pd.DataFrame(rows).dropna()
    df["source"] = "chinamoney"
    return df.drop_duplicates(subset=["date"]).sort_values("date").reset_index(drop=True)


def fetch_yield_history(
    http: HttpClient,
    start: dt.date,
    end: dt.date | None = None,
    pause: float = 1.3,
    max_months: int = 240,
) -> tuple[pd.DataFrame, list[str]]:
    """逐月拉取，返回 (df, 失败月份列表)。"""
    end = end or dt.date.today()
    frames: list[pd.DataFrame] = []
    errors: list[str] = []
    consecutive_403 = 0
    months = _month_ranges(start, end)
    for i, (s, e) in enumerate(months):
        if i >= max_months:
            errors.append(f"超过 {max_months} 个月上限，提前停止")
            break
        try:
            df = fetch_yield_month(http, s, e)
            if len(df):
                frames.append(df)
        except HttpError as err:
            errors.append(f"{s:%Y-%m}: {err}")
            if "403" in str(err):
                consecutive_403 += 1
                if consecutive_403 >= 3:
                    errors.append("连续 403，判定被限流，停止本次回补")
                    break
                time.sleep(8)
        else:
            consecutive_403 = 0
        if pause:
            time.sleep(pause)
    if not frames:
        return pd.DataFrame(columns=["date", "bond_yield_10y", "source"]), errors
    out = pd.concat(frames, ignore_index=True)
    return out.drop_duplicates(subset=["date"]).sort_values("date").reset_index(drop=True), errors
