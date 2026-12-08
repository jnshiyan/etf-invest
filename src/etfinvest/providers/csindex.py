"""中证指数官网：日频行情 + 官方滚动 PE_TTM + 成分股权重。"""
from __future__ import annotations

import datetime as dt
from io import BytesIO

import pandas as pd

from .http import HttpClient, HttpError

BASE = "https://www.csindex.com.cn/csindex-home"
PERF_URL = f"{BASE}/perf/index-perf"
WEIGHT_URL = (
    "https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/"
    "autofile/closeweight/{code}closeweight.xls"
)
REFERER = "https://www.csindex.com.cn/"


def fetch_perf(
    http: HttpClient,
    code: str,
    start: str = "19910101",
    end: str | None = None,
) -> tuple[pd.DataFrame, dict]:
    """返回 (日频 DataFrame, meta)。

    meta: {"name", "name_all"} —— 官方口径的指数名称。
    """
    end = end or dt.date.today().strftime("%Y%m%d")
    payload = http.get_json(
        PERF_URL,
        params={"indexCode": code, "startDate": start, "endDate": end},
        headers={"Referer": REFERER},
    )
    rows = payload.get("data") or []
    if not rows:
        raise HttpError(
            f"csindex 无数据: {code} ({payload.get('code')}/{payload.get('msg')})"
        )

    df = pd.DataFrame(rows)
    meta = {
        "name": str(df["indexNameCn"].iloc[0]),
        "name_all": str(df["indexNameCnAll"].iloc[0]),
    }
    out = pd.DataFrame(
        {
            "code": code,
            "date": pd.to_datetime(df["tradeDate"], format="%Y%m%d", errors="coerce"),
            "open": pd.to_numeric(df.get("open"), errors="coerce"),
            "high": pd.to_numeric(df.get("high"), errors="coerce"),
            "low": pd.to_numeric(df.get("low"), errors="coerce"),
            "close": pd.to_numeric(df.get("close"), errors="coerce"),
            "volume": pd.to_numeric(df.get("tradingVol"), errors="coerce"),
            "amount": pd.to_numeric(df.get("tradingValue"), errors="coerce"),
            # 中证口径 peg 即滚动市盈率 PE_TTM
            "pe_ttm": pd.to_numeric(df.get("peg"), errors="coerce"),
            "cons_count": pd.to_numeric(df.get("consNumber"), errors="coerce"),
        }
    )
    out = out.dropna(subset=["date", "close"]).sort_values("date")
    out["source"] = "csindex"
    return out.reset_index(drop=True), meta


def fetch_weights(http: HttpClient, code: str) -> pd.DataFrame:
    """成分股 + 权重（官方 xls 快照）。

    列为：日期 / 指数代码 / 指数名称 / ... / 成分代码 / 成分名称 / 交易所 / 权重(%)
    """
    raw = http.get_bytes(WEIGHT_URL.format(code=code), headers={"Referer": REFERER})
    xls = pd.read_excel(BytesIO(raw), header=0, engine="xlrd")
    if xls.shape[1] < 10:
        raise HttpError(f"csindex 权重文件列数异常: {code} {xls.shape}")
    df = pd.DataFrame(
        {
            "code": code,
            "as_of": pd.to_datetime(
                xls.iloc[:, 0].astype(str), format="%Y%m%d", errors="coerce"
            ),
            "stock_code": xls.iloc[:, 4].astype(str).str.zfill(6),
            "stock_name": xls.iloc[:, 5].astype(str),
            "exchange": xls.iloc[:, 7].astype(str),
            "weight": pd.to_numeric(xls.iloc[:, 9], errors="coerce"),
        }
    )
    df = df.dropna(subset=["as_of", "weight"])
    return df.sort_values("weight", ascending=False).reset_index(drop=True)
