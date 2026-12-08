"""内置指标模板（id 稳定，可被前端引用；也可导出成一段表达式分享）。"""
from __future__ import annotations

BUILTIN_INDICATORS: list[dict] = [
    {
        "id": "pe",
        "name": "PE_TTM",
        "expression": "pe",
        "description": "滚动市盈率，中证官网日频口径；缺失时用蛋卷周频按点位重锚",
    },
    {
        "id": "pb",
        "name": "PB",
        "expression": "pb",
        "description": "市净率，蛋卷周频按点位重锚成日频",
    },
    {
        "id": "pe_pb_avg",
        "name": "(PE+PB)/2",
        "expression": "(pe + pb) / 2",
        "description": "综合估值：PE 与 PB 的等权平均（大 V 常用口径）",
    },
    {
        "id": "earnings_yield",
        "name": "盈利收益率 1/PE",
        "expression": "1 / pe",
        "description": "E/P，可与国债收益率直接比较（不需要 PB 数据）",
    },
    {
        "id": "price_ma_dev",
        "name": "点位/一年均线",
        "expression": "close / close.ma(1y) - 1",
        "description": "相对自身一年均线的偏离幅度，纯价格口径、永远有数据",
    },
    {
        "id": "erp",
        "name": "股债利差",
        "expression": "1 / pe - bond_yield",
        "description": "盈利收益率(E/P) − 10Y 国债收益率，越高越便宜",
    },
    {
        "id": "dy_spread",
        "name": "股息率-国债",
        "expression": "dividend_yield_est - bond_yield",
        "description": "股息率相对无风险收益的溢价（股息率用估算序列，见说明）",
    },
    {
        "id": "pe_ma_dev",
        "name": "PE / 一年均线",
        "expression": "pe / pe.ma(1y)",
        "description": "PE 相对自身一年均线的偏离倍数",
    },
    {
        "id": "pe_zscore",
        "name": "PE 偏离度 z",
        "expression": "pe.zscore(3y)",
        "description": "PE 相对近 3 年均值的标准差倍数",
    },
    {
        "id": "pe_pct",
        "name": "PE 分位曲线",
        "expression": "pe.percentile(10y)",
        "description": "每个时点往前 10 年的滚动分位（0~1）",
    },
    {
        "id": "pb_pct",
        "name": "PB 分位曲线",
        "expression": "pb.percentile(10y)",
        "description": "每个时点往前 10 年的滚动分位（0~1）",
    },
    {
        "id": "roe",
        "name": "ROE",
        "expression": "roe",
        "description": "净资产收益率（蛋卷快照序列）",
    },
    {
        "id": "dividend_yield",
        "name": "股息率",
        "expression": "dividend_yield",
        "description": "股息率序列",
    },
    {
        "id": "pe_pct_vs_pb",
        "name": "PE分位 - PB分位",
        "expression": "pe.percentile(10y) - pb.percentile(10y)",
        "description": "盈利与净资产的估值分歧，>0 说明盈利端更贵",
    },
]

BUILTIN_IDS = {b["id"] for b in BUILTIN_INDICATORS}


def get_builtin(indicator_id: str) -> dict | None:
    for b in BUILTIN_INDICATORS:
        if b["id"] == indicator_id:
            return b
    return None
