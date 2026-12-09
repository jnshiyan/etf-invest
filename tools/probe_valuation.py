"""一次性探针：确认各候选源到底能给出多新的 PB / PS / 股息率。

决策规则（写死在输出里，避免事后凭印象争论）：
- 能给「日频到最新交易日」→ 直接接，不做任何外推
- 只给「当前值」→ 快照累积 + 按点位重锚，UI 必须标快照日期
- 什么都没有 → 不造数据，UI 禁用该口径

用法：
    python tools/probe_valuation.py            # 默认探 000300 / 000510
    python tools/probe_valuation.py 000300 000905
"""
from __future__ import annotations

import json
import sys
from typing import Any

import pandas as pd

sys.path.insert(0, "src")

from etfinvest.catalog import to_danjuan_code  # noqa: E402
from etfinvest.providers.http import HttpClient, HttpError  # noqa: E402

DANJUAN = "https://danjuanfunds.com/djapi/index_eva"
CSINDEX_PERF = "https://www.csindex.com.cn/csindex-home/perf/index-perf"
REFERER = "https://danjuanfunds.com/"


def _last(series: pd.Series) -> str:
    s = series.dropna()
    return s.index[-1].strftime("%Y-%m-%d") if len(s) else "—"


def probe_danjuan_history(http: HttpClient, code: str, kind: str, day: str) -> dict[str, Any]:
    dj = to_danjuan_code(code)
    col = kind.split("_")[0]
    try:
        payload = http.get_json(
            f"{DANJUAN}/{kind}/{dj}", params={"day": day}, headers={"Referer": REFERER}
        )
    except HttpError as e:
        return {"source": f"danjuan {kind} day={day}", "ok": False, "why": str(e)[:120]}
    data = payload.get("data") or {}
    rows = data.get(f"index_eva_{col}_growths") or []
    if not rows:
        return {"source": f"danjuan {kind} day={day}", "ok": False, "why": f"no rows ({payload.get('message')})"}
    df = pd.DataFrame(rows)
    s = pd.Series(
        pd.to_numeric(df[col], errors="coerce").values,
        index=pd.to_datetime(df["ts"], unit="ms").dt.normalize(),
    ).dropna()
    return {
        "source": f"danjuan {kind} day={day}",
        "ok": True,
        "points": int(len(s)),
        "first": s.index[0].strftime("%Y-%m-%d") if len(s) else "—",
        "last": _last(s),
        "step_days_median": float(s.index.to_series().diff().dt.days.median() or 0) if len(s) > 2 else 0,
    }


def probe_danjuan_detail(http: HttpClient, code: str) -> dict[str, Any]:
    dj = to_danjuan_code(code)
    try:
        payload = http.get_json(f"{DANJUAN}/detail/{dj}", headers={"Referer": REFERER})
    except HttpError as e:
        return {"source": "danjuan detail", "ok": False, "why": str(e)[:120]}
    data = payload.get("data")
    if not data:
        return {"source": "danjuan detail", "ok": False, "why": "empty"}
    keys = ("ts", "pe", "pb", "ps", "yeild", "roe", "pb_percentile", "pe_percentile")
    ts = data.get("ts")
    when = pd.to_datetime(ts, unit="ms").strftime("%Y-%m-%d %H:%M") if ts else "—"
    return {
        "source": "danjuan detail",
        "ok": True,
        "as_of": when,
        "fields": {k: data.get(k) for k in keys if k in data},
        "extra_fields": sorted(k for k in data if k not in keys)[:18],
    }


def probe_csindex(http: HttpClient, code: str) -> dict[str, Any]:
    try:
        payload = http.get_json(
            CSINDEX_PERF,
            params={"indexCode": code},
            headers={"Referer": "https://www.csindex.com.cn/"},
        )
    except HttpError as e:
        return {"source": "csindex index-perf", "ok": False, "why": str(e)[:120]}
    data = payload.get("data")
    if not data:
        return {"source": "csindex index-perf", "ok": False, "why": str(payload)[:120]}
    item = data[0] if isinstance(data, list) else data
    if isinstance(item, str):
        item = json.loads(item)
    wanted = {k: v for k, v in item.items() if any(t in k.lower() for t in ("pe", "pb", "ps", "div", "roe", "date"))}
    return {"source": "csindex index-perf", "ok": True, "fields": wanted}


def main() -> None:
    codes = sys.argv[1:] or ["000300", "000510"]
    http = HttpClient(timeout=15, retries=1)
    for code in codes:
        print(f"\n=== {code} ===")
        out: list[dict[str, Any]] = []
        for kind in ("pb_history", "pe_history"):
            for day in ("all", "5y", "1y"):
                out.append(probe_danjuan_history(http, code, kind, day))
        out.append(probe_danjuan_detail(http, code))
        out.append(probe_csindex(http, code))
        for row in out:
            print(json.dumps(row, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
