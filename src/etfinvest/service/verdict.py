"""结论层：把「贵不贵 / 量能冷不冷 / 盈利在改善还是恶化」算成可解释的结论。

三个结论都只用库里的序列，不引入任何外部预期数据：

- 估值：当前口径在滚动窗口内的分位（复用引擎已有的分位能力）
- 量能：成交额（收盘点位 × 成交量）的 20 日均值，在窗口内的滚动分位
- 盈利：ROE（PB/PE 派生）相对 244 个交易日前的**已实现**变化

措辞刻意避开「资金流」「增速」：本项目没有资金流向，也没有一致预期数据，
把量能叫成“资金”、把已实现变化叫成“增速”，就是编造。
"""
from __future__ import annotations

from typing import Any

import pandas as pd

from ..indicators import expr as ex

UNKNOWN = "unknown"

EASY, HARD = 0.3, 0.7


def _last_valid(series: pd.Series) -> tuple[Any, float] | tuple[None, None]:
    s = series.dropna()
    if not len(s):
        return None, None
    return s.index[-1], float(s.iloc[-1])


def _rank(series: pd.Series, rows: int | None) -> float | None:
    """当前值在「含当日的最后 rows 根」里的分位；样本不足返回 None。"""
    s = series.dropna()
    if not len(s):
        return None
    cur = float(s.iloc[-1])
    win = s if rows is None else s.iloc[-int(rows) :]
    values = win.dropna()
    if len(values) < 2:
        return None
    return float((values <= cur).mean())


def _split(pct: float | None, low: str, mid: str, high: str, name: str) -> tuple[str, str]:
    if pct is None:
        return UNKNOWN, f"{name}不可比"
    if pct < EASY:
        return "cheap", low
    if pct > HARD:
        return "rich", high
    return "fair", mid


def valuation_verdict(percentile: float | None, window_label: str = "5 年") -> dict:
    level, label = _split(percentile, "估值偏低", "估值适中", "估值偏高", "估值")
    detail = (
        "窗口内样本不足"
        if percentile is None
        else f"近{window_label}分位 {percentile * 100:.1f}%"
    )
    return {
        "kind": "valuation",
        "level": level,
        "label": label,
        "detail": detail,
        "caliber": (
            f"口径：当前值在最近{window_label}滚动窗口内的分位；"
            "低于 30% 记为偏低、高于 70% 记为偏高。窗口越长越接近长期估值中枢。"
        ),
    }


def volume_verdict(frame: pd.DataFrame, window: str = "3y", window_label: str = "3 年") -> dict:
    if frame is None or not {"close", "volume"} <= set(frame.columns):
        return {
            "kind": "volume",
            "level": UNKNOWN,
            "label": "量能不可用",
            "detail": "缺少点位或成交量",
            "caliber": "口径：成交额 = 收盘点位 × 成交量。",
        }
    amount = (frame["close"] * frame["volume"]).replace([float("inf"), float("-inf")], pd.NA)
    amount = pd.to_numeric(amount, errors="coerce")
    smooth = amount.rolling(20, min_periods=10).mean()
    pct = _rank(smooth, ex.window_to_rows(window))
    level, label = _split(pct, "量能偏冷", "量能常态", "量能活跃", "量能")
    detail = "样本不足" if pct is None else f"20 日均成交额处于近{window_label} {pct * 100:.0f}% 分位"
    return {
        "kind": "volume",
        "level": level,
        "label": label,
        "detail": detail,
        "caliber": (
            f"口径：成交额（收盘点位 × 成交量）的 20 日均值，在最近{window_label}的滚动分位。"
            "这是量能强弱，不是资金流向——本工具没有资金流数据。"
        ),
    }


def roe_trend_verdict(
    frame: pd.DataFrame, lookback: int = 244, threshold: float = 0.005
) -> dict:
    caliber = (
        f"口径：ROE（PB/PE 派生）相对 {lookback} 个交易日前的变化，"
        f"±{threshold * 100:.1f} 个百分点以内记为走平。这是已实现的变化，不是一致预期增速。"
    )
    if frame is None or "roe" not in frame.columns:
        return {
            "kind": "roe",
            "level": UNKNOWN,
            "label": "ROE 不可用",
            "detail": "缺少 ROE 序列",
            "caliber": caliber,
        }
    roe = frame["roe"].dropna()
    if len(roe) < lookback + 2:
        return {
            "kind": "roe",
            "level": UNKNOWN,
            "label": "ROE 不可用",
            "detail": f"历史不足 {lookback} 个交易日",
            "caliber": caliber,
        }
    cur = float(roe.iloc[-1])
    prev = float(roe.iloc[-lookback - 1])
    delta = cur - prev
    if delta > threshold:
        level, label = "rich", "ROE 走高"
    elif delta < -threshold:
        level, label = "cheap", "ROE 走低"
    else:
        level, label = "fair", "ROE 走平"
    return {
        "kind": "roe",
        "level": level,
        "label": label,
        "detail": f"ROE {cur * 100:.2f}%，一年前 {prev * 100:.2f}%（{delta * 100:+.2f}pct）",
        "caliber": caliber,
    }


def build_verdicts(
    frame: pd.DataFrame, percentile: float | None, window_label: str = "5 年"
) -> dict:
    """首屏三个结论，固定顺序：量能 / 估值 / 盈利。"""
    return {
        "volume": volume_verdict(frame, "3y", "3 年"),
        "valuation": valuation_verdict(percentile, window_label),
        "roe": roe_trend_verdict(frame),
    }
