"""结论层：三个徽标必须「有数才说结论」，而且口径要跟着结论一起出去。"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from etfinvest.service import verdict as vd


def _frame(periods: int = 400, *, roe_slope: float = 0.0, amount_scale: float = 1.0) -> pd.DataFrame:
    dates = pd.bdate_range("2021-01-01", periods=periods)
    idx = np.arange(periods, dtype="float64")
    return pd.DataFrame(
        {
            "close": 100 + idx * 0.1,
            "volume": (1e6 + idx * 1e3) * amount_scale,
            "roe": 0.10 + roe_slope * idx / periods,
        },
        index=pd.Index(dates, name="date"),
    )


def test_valuation_verdict_levels():
    assert vd.valuation_verdict(0.10)["label"] == "估值偏低"
    assert vd.valuation_verdict(0.50)["label"] == "估值适中"
    assert vd.valuation_verdict(0.90)["label"] == "估值偏高"
    # 边界：等于阈值不算极端
    assert vd.valuation_verdict(0.30)["label"] == "估值适中"
    assert vd.valuation_verdict(0.70)["label"] == "估值适中"


def test_valuation_verdict_unknown_is_honest():
    v = vd.valuation_verdict(None)
    assert v["level"] == "unknown"
    assert "不可比" in v["label"]
    assert v["caliber"]


def test_valuation_caliber_mentions_thresholds():
    v = vd.valuation_verdict(0.2, "5 年")
    assert "30%" in v["caliber"] and "70%" in v["caliber"]
    assert "5 年" in v["detail"]


def test_volume_verdict_rises_with_amount():
    low = vd.volume_verdict(_frame(amount_scale=1.0)).get("level")
    high = vd.volume_verdict(_frame(amount_scale=50.0))
    assert low in {"cheap", "fair", "rich"}
    # 同一序列的均值恒定，分位固定为 1.0（当前值 ≥ 全部历史）→ 活跃
    assert high["level"] == "rich"
    assert high["label"] == "量能活跃"


def test_volume_caliber_says_not_fund_flow():
    v = vd.volume_verdict(_frame())
    assert "不是资金流向" in v["caliber"]


def test_volume_without_columns_is_unknown():
    v = vd.volume_verdict(pd.DataFrame({"close": [1.0]}))
    assert v["level"] == "unknown"
    assert v["label"] == "量能不可用"


def test_roe_trend_up_down_flat():
    up = vd.roe_trend_verdict(_frame(roe_slope=0.05))
    down = vd.roe_trend_verdict(_frame(roe_slope=-0.05))
    flat = vd.roe_trend_verdict(_frame(roe_slope=0.0))
    assert up["label"] == "ROE 走高"
    assert down["label"] == "ROE 走低"
    assert flat["label"] == "ROE 走平"


def test_roe_caliber_says_realized_not_consensus():
    v = vd.roe_trend_verdict(_frame(roe_slope=0.05))
    assert "不是一致预期" in v["caliber"]


def test_roe_needs_enough_history():
    v = vd.roe_trend_verdict(_frame(periods=100))
    assert v["level"] == "unknown"


def test_build_verdicts_has_three_with_caliber():
    out = vd.build_verdicts(_frame(), 0.42, "5 年")
    assert set(out) == {"volume", "valuation", "roe"}
    for v in out.values():
        assert v["caliber"] and v["label"] and v["kind"] in {"volume", "valuation", "roe"}


@pytest.mark.parametrize("pct,level", [(0.05, "cheap"), (0.5, "fair"), (0.95, "rich")])
def test_valuation_level_mapping(pct, level):
    assert vd.valuation_verdict(pct)["level"] == level
