"""序列服务：PB 日频重锚、PE 兜底、分位随任意时点变化。"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from etfinvest.catalog import guess_market, to_danjuan_code
from etfinvest.service.series import SeriesService
from etfinvest.store.db import Database

CODE = "000300"


@pytest.fixture()
def svc(tmp_path) -> SeriesService:
    db = Database(tmp_path / "t.duckdb")
    dates = pd.bdate_range("2020-01-01", periods=120)
    daily = pd.DataFrame(
        {
            "code": CODE,
            "date": dates,
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100 + np.arange(120, dtype="float64"),
            "volume": 1e6,
            "amount": 1e9,
            # 只有前 60 天有官方 PE，用来验证兜底
            "pe_ttm": np.r_[10 + np.arange(60) * 0.1, np.full(60, np.nan)],
            "cons_count": 300.0,
            "source": "test",
        }
    )
    db.upsert("index_daily", daily, ["code", "date"])

    # 周频 PB：锚在每周最后一个交易日
    weekly_dates = dates[4::5]
    weekly = pd.DataFrame(
        {
            "code": CODE,
            "date": weekly_dates,
            "pe": 10.5,
            "pb": 1.2,
            "dividend_yield": 0.03,
            "roe": 0.1,
            "source": "test",
        }
    )
    db.upsert("index_valuation_weekly", weekly, ["code", "date"])
    db.upsert(
        "index_meta",
        pd.DataFrame(
            [
                {
                    "code": CODE,
                    "name": "测试指数",
                    "name_all": "测试指数全称",
                    "market": "SH",
                    "category": "宽基",
                    "danjuan_code": "SH000300",
                    "has_pe": True,
                    "has_pb": True,
                    "has_constituents": False,
                    "first_date": dates[0].date(),
                    "last_date": dates[-1].date(),
                    "note": None,
                    "updated_at": pd.Timestamp.now(),
                }
            ]
        ),
        ["code"],
    )
    db.upsert(
        "index_constituent",
        pd.DataFrame(
            [
                {
                    "code": CODE,
                    "as_of": pd.Timestamp("2020-06-30"),
                    "stock_code": "600519",
                    "stock_name": "贵州茅台",
                    "exchange": "上海证券交易所",
                    "weight": 4.0,
                },
                {
                    "code": CODE,
                    "as_of": pd.Timestamp("2020-06-30"),
                    "stock_code": "000001",
                    "stock_name": "平安银行",
                    "exchange": "深圳证券交易所",
                    "weight": 1.0,
                },
            ]
        ),
        ["code", "as_of", "stock_code"],
    )
    return SeriesService(db)


def test_pb_reanchored_daily(svc: SeriesService):
    frame, meta = svc.load_frame(CODE)
    assert meta["has_pb"]
    # 锚点日：PB 应等于周频值
    weekly_dates = frame.index[4::5]
    assert frame.loc[weekly_dates[0], "pb"] == pytest.approx(1.2, rel=1e-9)
    # 锚点之后、下一个锚点之前：PB 按收盘价等比缩放（BPS 视为不变）
    anchor = weekly_dates[0]
    nxt = frame.index[5]
    expected = 1.2 * frame.loc[nxt, "close"] / frame.loc[anchor, "close"]
    assert frame.loc[nxt, "pb"] == pytest.approx(expected, rel=1e-9)
    # 第一天没有锚点 → 空（不编造）
    assert pd.isna(frame["pb"].iloc[0])


def test_pe_falls_back_to_weekly(svc: SeriesService):
    frame, meta = svc.load_frame(CODE)
    assert frame["pe"].iloc[0] == pytest.approx(10.0)
    # 官方 PE 缺失后，用周频 PE 按点位重锚：两个锚点之间 PE 随点位变化
    # 官方 PE 只在前 60 天存在，所以取第 70 天看兑底
    anchor = frame.index[69]  # 周频锚点（index 4::5 → 69 是锚点）
    mid = frame.index[70]
    expected = 10.5 * frame.loc[mid, "close"] / frame.loc[anchor, "close"]
    assert frame.loc[mid, "pe"] == pytest.approx(expected, rel=1e-9)
    assert not pd.isna(frame["pe"].iloc[-1])
    assert "reanchored" in meta["pe_source"]


def test_dividend_yield_estimate_covers_history(svc: SeriesService):
    frame, _ = svc.load_frame(CODE)
    assert frame["dividend_yield_est"].notna().all()


def test_chart_payload_shape(svc: SeriesService):
    payload = svc.chart_payload(CODE, ["pe", "pb", "(pe+pb)/2"], window="1y")
    assert payload["meta"]["code"] == CODE
    n = len(payload["dates"])
    assert n == 120
    assert len(payload["price"]["close"]) == n
    for item in payload["indicators"]:
        assert "error" not in item, item
        assert len(item["values"]) == n
        assert len(item["p30"]) == n
    assert payload["dates"][0] == "2020-01-01"


def test_chart_payload_reports_bad_expression(svc: SeriesService):
    payload = svc.chart_payload(CODE, ["pe", "pe + nope"])
    assert "error" in payload["indicators"][1]


def test_chart_payload_window_slice(svc: SeriesService):
    payload = svc.chart_payload(CODE, ["pe"], start="2020-03-01", end="2020-04-01")
    assert payload["dates"][0] >= "2020-03-02"
    assert payload["dates"][-1] <= "2020-04-01"


def test_percentile_changes_with_cursor(svc: SeriesService):
    """任意时点：窗口起点跟着光标走，而不是固定「今天往前 10 年」。"""
    early = svc.percentile_at(CODE, "close", "2020-02-03", "1m")
    late = svc.percentile_at(CODE, "close", "2020-06-01", "1m")
    assert early["ok"] and late["ok"]
    assert early["window_start"] != late["window_start"]
    assert early["date"] == "2020-02-03"
    assert late["date"] == "2020-06-01"
    # 单调上升序列 → 当前时点就是窗口最高点
    assert late["percentile"] == pytest.approx(1.0)
    assert early["percentile"] == pytest.approx(1.0)


def test_snapshot_multiple_indicators(svc: SeriesService):
    res = svc.snapshot_at(CODE, ["pe", "(pe+pb)/2"], "2020-05-01", "1y")
    assert res["as_of"] == "2020-05-01"
    assert len(res["indicators"]) == 2
    assert all(item["ok"] for item in res["indicators"])


def test_constituents_sorted_by_weight(svc: SeriesService):
    res = svc.constituents(CODE, limit=10)
    assert res["count"] == 2
    assert res["items"][0]["stock_name"] == "贵州茅台"
    assert res["as_of"] == "2020-06-30"


def test_list_indices(svc: SeriesService):
    items = svc.list_indices()
    assert len(items) == 1
    assert items[0]["name"] == "测试指数"
    assert svc.list_indices("测试")[0]["code"] == CODE
    assert svc.list_indices("zzz") == []


def test_missing_code_raises(svc: SeriesService):
    with pytest.raises(KeyError):
        svc.load_frame("999999")


@pytest.mark.parametrize(
    "code,market,danjuan",
    [
        ("000300", "SH", "SH000300"),
        ("399006", "SZ", "SZ399006"),
        ("930997", "CSI", "CSI930997"),
        ("h30269", "CSI", "CSIH30269"),
    ],
)
def test_code_mapping(code, market, danjuan):
    assert guess_market(code) == market
    assert to_danjuan_code(code) == danjuan


# ------------------------------------------------------------ 五档分区 / 首屏
def test_bands_three_five_off(svc: SeriesService):
    three = svc.chart_payload(CODE, ["pe"], window="1y")
    five = svc.chart_payload(CODE, ["pe"], window="1y", bands=5)
    off = svc.chart_payload(CODE, ["pe"], window="1y", bands=0)
    assert "p30" in three["indicators"][0] and "p20" not in three["indicators"][0]
    assert "p20" in five["indicators"][0] and "p80" in five["indicators"][0]
    assert "p30" not in off["indicators"][0] and "p50" not in off["indicators"][0]


def test_overview_shape(svc: SeriesService):
    d = svc.overview_payload(CODE, "pe", window="1y", range_key="all")
    assert d["ok"] is True
    assert d["metric"] == "pe" and d["label"] == "PE_TTM"
    assert d["value"] is not None and d["last_date"]
    assert set(d["zones"]) == {"p20", "p40", "p50", "p60", "p80"}
    assert d["percentiles"]["window"]["ok"] and d["percentiles"]["all"]["ok"]
    assert len(d["dates"]) == len(d["values"]) == len(d["zones"]["p50"])
    for kind in ("volume", "valuation", "roe"):
        assert d["verdicts"][kind]["caliber"], kind
        assert d["verdicts"][kind]["label"]


def test_overview_zones_monotonic(svc: SeriesService):
    d = svc.overview_payload(CODE, "pe", window="1y")
    keys = ("p20", "p40", "p50", "p60", "p80")
    checked = 0
    for i in range(len(d["dates"])):
        vals = [d["zones"][k][i] for k in keys]
        if any(v is None for v in vals):
            continue
        assert vals == sorted(vals), (i, vals)
        checked += 1
    assert checked > 60  # 前 30 个交易日样本不足，分位线从那里才开始


def test_overview_percentile_matches_percentile_at(svc: SeriesService):
    d = svc.overview_payload(CODE, "pe", window="1y")
    ref = svc.percentile_at(CODE, "pe", None, "1y")
    assert d["percentiles"]["window"]["percentile"] == pytest.approx(ref["percentile"], abs=1e-9)


def test_overview_rejects_unknown_metric(svc: SeriesService):
    with pytest.raises(ValueError):
        svc.overview_payload(CODE, "nope")


def test_overview_missing_metric_is_explicit(svc: SeriesService):
    # 测试库里没有 PS：不能报 500，也不能编数字，要明确指出不可用
    d = svc.overview_payload(CODE, "ps")
    assert d["ok"] is False
    assert "PS" in d["error"] or "ps" in d["error"]


def test_meta_exposes_valuation_anchor(svc: SeriesService):
    _, meta = svc.load_frame(CODE)
    assert meta["valuation_last_date"] == meta["last_date"]  # 夹具里周频锚到最新
    assert meta["valuation_stale_days"] == 0
    assert meta["has_ps"] is False
    assert meta["coverage"]["close"] == 1.0


def test_stale_days_grow_when_anchor_old(svc: SeriesService):
    svc.db.conn.execute("DELETE FROM index_valuation_weekly WHERE date >= '2020-06-01'")
    svc.invalidate(CODE)
    _, meta = svc.load_frame(CODE)
    assert meta["valuation_last_date"] < meta["last_date"]
    assert meta["valuation_stale_days"] > 0
