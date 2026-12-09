"""蛋卷基金：周频 PE/PB 历史序列 + 估值快照。"""
from __future__ import annotations

import pandas as pd

from .http import HttpClient, HttpError

BASE = "https://danjuanfunds.com/djapi/index_eva"
REFERER = "https://danjuanfunds.com/"


def _series(http: HttpClient, kind: str, dj_code: str) -> pd.DataFrame:
    """kind: pe_history | pb_history。返回 date + 该指标列。"""
    payload = http.get_json(
        f"{BASE}/{kind}/{dj_code}",
        params={"day": "all"},
        headers={"Referer": REFERER},
    )
    col = kind.split("_")[0]  # pe / pb
    data = payload.get("data") or {}
    rows = data.get(f"index_eva_{col}_growths")
    if not rows:
        raise HttpError(f"蛋卷 {kind} 无数据: {dj_code} ({payload.get('message')})")
    df = pd.DataFrame(rows)
    out = pd.DataFrame(
        {
            "date": pd.to_datetime(df["ts"], unit="ms").dt.normalize(),
            col: pd.to_numeric(df[col], errors="coerce"),
        }
    )
    return out.dropna().drop_duplicates(subset=["date"]).sort_values("date")


def fetch_pe_weekly(http: HttpClient, dj_code: str) -> pd.DataFrame:
    return _series(http, "pe_history", dj_code)


def fetch_pb_weekly(http: HttpClient, dj_code: str) -> pd.DataFrame:
    return _series(http, "pb_history", dj_code)


def fetch_roe_weekly(http: HttpClient, dj_code: str) -> pd.DataFrame:
    """ROE 历史（周频）。

    有这一列就用官方序列，别拿 PB/PE 去反推 ROE 再当成「官方 ROE」。
    """
    payload = http.get_json(
        f"{BASE}/roe_history/{dj_code}",
        params={"day": "all"},
        headers={"Referer": REFERER},
    )
    data = payload.get("data") or {}
    rows = data.get("index_eva_roe_growths")
    if not rows:
        raise HttpError(f"蛋卷 roe_history 无数据: {dj_code} ({payload.get('message')})")
    df = pd.DataFrame(rows)
    out = pd.DataFrame(
        {
            "date": pd.to_datetime(df["ts"], unit="ms").dt.normalize(),
            "roe": pd.to_numeric(df["roe"], errors="coerce"),
        }
    )
    return out.dropna().drop_duplicates(subset=["date"]).sort_values("date")


def fetch_detail(http: HttpClient, dj_code: str) -> dict:
    """当前快照：pe / pb / roe / 股息率 / 国债收益率 / 分位。"""
    payload = http.get_json(f"{BASE}/detail/{dj_code}", headers={"Referer": REFERER})
    data = payload.get("data")
    if not data:
        raise HttpError(f"蛋卷 detail 无数据: {dj_code} ({payload.get('message')})")
    return data
