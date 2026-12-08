"""指标表达式引擎的单元测试（安全边界 + 计算正确性）。"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from etfinvest.indicators import expr as ex


@pytest.fixture()
def frame() -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=300, freq="D")
    n = np.arange(300, dtype="float64")
    return pd.DataFrame(
        {
            "close": 100 + n,
            "open": 100 + n,
            "high": 101 + n,
            "low": 99 + n,
            "volume": 1e6,
            "pe": 10 + n / 10,
            "pb": 1.5 + n / 100,
            "dividend_yield": 0.02,
            "dividend_yield_est": 0.02,
            "roe": 0.1,
            "bond_yield": 0.017,
            "cons_count": 300.0,
        },
        index=idx,
    )


def test_arithmetic(frame):
    got = ex.evaluate("(pe + pb) / 2", frame)
    expected = (frame["pe"] + frame["pb"]) / 2
    pd.testing.assert_series_equal(got, expected, check_names=False)


def test_window_tokens_normalized(frame):
    assert ex.normalize("pe.percentile(10y)") == 'pe.percentile("10y")'
    assert ex.window_to_rows("10y") == 2440
    assert ex.window_to_rows("3m") == 63
    assert ex.window_to_rows("52w") == 260
    assert ex.window_to_rows("all") is None
    assert ex.window_to_rows(250) == 250


def test_ma_and_percentile(frame):
    ma = ex.evaluate("pe.ma(20)", frame)
    assert np.isnan(ma.iloc[0])
    assert ma.iloc[-1] == pytest.approx(frame["pe"].iloc[-20:].mean())

    pct = ex.evaluate("pe.percentile(30)", frame)
    tail = frame["pe"].iloc[-30:]
    assert pct.iloc[-1] == pytest.approx(float((tail <= tail.iloc[-1]).mean()))


def test_percentile_is_rolling_not_global(frame):
    """分位必须逐时点滚动：序列单调上升 → 每个时点都接近 100%。"""
    pct = ex.evaluate("pe.percentile(10y)", frame).dropna()
    assert len(pct) > 200
    assert (pct > 0.95).mean() > 0.95


def test_quantile_band(frame):
    q = ex.evaluate("pe.quantile(0.3, 50)", frame)
    manual = frame["pe"].iloc[-50:].quantile(0.3)
    assert q.iloc[-1] == pytest.approx(manual)


def test_percentile_at_specific_date(frame):
    series = ex.evaluate("pe", frame)
    res = ex.percentile_at(series, "2020-06-30", 100)
    assert res["ok"]
    assert res["date"] == "2020-06-30"
    window = series.loc[:"2020-06-30"].iloc[-100:]
    assert res["percentile"] == pytest.approx(float((window <= window.iloc[-1]).mean()))


def test_division_by_zero_yields_nan(frame):
    out = ex.evaluate("pe / (pb - pb)", frame)
    assert out.isna().all()


# ---------------------------------------------------------------- 安全边界
@pytest.mark.parametrize(
    "bad",
    [
        "__import__('os').system('echo hi')",
        "open('/etc/passwd')",
        "pe.__class__",
        "pe.__class__.__mro__",
        "(pe).__dict__",
        "[x for x in range(3)]",
        "lambda: 1",
        "pe[0]",
        "ma(pe, 10, 20, 30, 40)",
        "eval('1')",
        "exec('1')",
        "pe @ pb",
        "not pe",
        "pe if pb else pb",
        "",
        "pe +",
        "a" * (ex.MAX_EXPR_LEN + 2),
    ],
)
def test_rejects_dangerous_expressions(bad, frame):
    with pytest.raises(ex.ExprError):
        ex.evaluate(bad, frame)


def test_unknown_variable_message(frame):
    with pytest.raises(ex.ExprError) as ei:
        ex.evaluate("pe + nope", frame)
    assert "nope" in str(ei.value)
