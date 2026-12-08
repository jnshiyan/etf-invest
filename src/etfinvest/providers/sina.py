"""新浪行情：日线兜底（单次最多约 1023 根）。"""
from __future__ import annotations

import pandas as pd

from .http import HttpClient, HttpError

KLINE_URL = (
    "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
)
REFERER = "https://finance.sina.com.cn/"


def to_sina_symbol(code: str) -> str:
    code = code.upper()
    if code.startswith(("399", "38")):
        return f"sz{code}"
    return f"sh{code}"


def fetch_daily(http: HttpClient, code: str, datalen: int = 1023) -> pd.DataFrame:
    payload = http.get_json(
        KLINE_URL,
        params={
            "symbol": to_sina_symbol(code),
            "scale": 240,
            "ma": "no",
            "datalen": datalen,
        },
        headers={"Referer": REFERER},
    )
    if not isinstance(payload, list) or not payload:
        raise HttpError(f"新浪无数据: {code}")
    df = pd.DataFrame(payload)
    out = pd.DataFrame(
        {
            "code": code,
            "date": pd.to_datetime(df["day"], errors="coerce").dt.normalize(),
            "open": pd.to_numeric(df.get("open"), errors="coerce"),
            "high": pd.to_numeric(df.get("high"), errors="coerce"),
            "low": pd.to_numeric(df.get("low"), errors="coerce"),
            "close": pd.to_numeric(df.get("close"), errors="coerce"),
            "volume": pd.to_numeric(df.get("volume"), errors="coerce"),
            "amount": pd.NA,
            "pe_ttm": pd.NA,
            "cons_count": pd.NA,
        }
    )
    out = out.dropna(subset=["date", "close"]).sort_values("date")
    out["source"] = "sina"
    return out.reset_index(drop=True)
