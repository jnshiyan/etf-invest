"""指标表达式引擎。

设计要点：
- 用户输入的是**表达式字符串**，不是写死的指标；
- 后端用 AST 白名单求值（**不是 eval**），只允许四则运算、变量名、白名单函数；
- 变量是整条时间序列（pandas Series），所以任何指标天然对「任意时点」成立。

例：
    (pe + pb) / 2
    1 / pe - bond_yield
    pe.ma(244)
    pe.percentile(10y)
    pe.quantile(0.3, 10y)
"""
from __future__ import annotations

import ast
import re
from typing import Any, Callable

import numpy as np
import pandas as pd

# 交易日近似换算（A 股每年约 242~244 个交易日）
UNIT_DAYS = {"d": 1, "w": 5, "m": 21, "y": 244}

VARIABLES = {
    "close": "收盘点位",
    "open": "开盘点位",
    "high": "最高点位",
    "low": "最低点位",
    "volume": "成交量",
    "pe": "市盈率 PE_TTM",
    "pb": "市净率 PB",
    "dividend_yield": "股息率",
    "dividend_yield_est": "股息率(估算)",
    "roe": "ROE",
    "bond_yield": "10Y 国债收益率",
    "cons_count": "成分股数量",
}

MAX_EXPR_LEN = 400

_WINDOW_TOKEN = re.compile(r"(?<![\w.\"])(\d+(?:\.\d+)?)([dwmy])(?![\w\"])")


class ExprError(ValueError):
    pass


def normalize(expr: str) -> str:
    """把 10y / 3m 这类窗口写法变成字符串参数，交给 Python 解析。"""
    if not isinstance(expr, str):
        raise ExprError("表达式必须是字符串")
    expr = expr.strip()
    if not expr:
        raise ExprError("表达式为空")
    if len(expr) > MAX_EXPR_LEN:
        raise ExprError(f"表达式过长（>{MAX_EXPR_LEN} 字符）")
    return _WINDOW_TOKEN.sub(r'"\1\2"', expr)


def window_to_rows(value: Any) -> int | None:
    """窗口参数归一化成「交易日根数」；None/"all" 表示全历史。"""
    if value is None:
        return None
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        s = value.strip().lower()
        if s in {"all", "max", ""}:
            return None
        m = re.fullmatch(r"(\d+(?:\.\d+)?)([dwmy])?", s)
        if not m:
            raise ExprError(f"无法识别的窗口: {value}")
        n = float(m.group(1))
        unit = m.group(2) or "d"
        return max(1, int(round(n * UNIT_DAYS[unit])))
    raise ExprError(f"无法识别的窗口: {value!r}")


# --------------------------------------------------------------------- 函数
def _as_series(x: Any, index: pd.Index) -> pd.Series:
    if isinstance(x, pd.Series):
        return x.astype("float64")
    if isinstance(x, (int, float, np.number)):
        return pd.Series(float(x), index=index, dtype="float64")
    raise ExprError(f"无法作为序列参与运算: {type(x).__name__}")


def _rolling_pct_rank(s: pd.Series, w: int | None) -> pd.Series:
    """当前值在「含当日的滚动窗口」里的分位（0~1）。

    分块向量化：窗口矩阵按行块比较，避免逐行 Python 循环。
    """
    arr = s.to_numpy(dtype="float64")
    n = len(arr)
    out = np.full(n, np.nan)
    if n == 0:
        return pd.Series(out, index=s.index)
    ww = n if w is None else min(max(int(w), 1), n)
    pad = np.concatenate([np.full(ww - 1, np.nan), arr])
    span = np.arange(ww)
    block = 1024
    for start in range(0, n, block):
        stop = min(start + block, n)
        rows = np.arange(start, stop)[:, None] + span[None, :]
        win = pad[rows]
        cur = arr[start:stop][:, None]
        valid = ~np.isnan(win)
        filled = valid.sum(axis=1)
        le = (np.where(valid, win, np.inf) <= cur).sum(axis=1)
        nan_cur = np.isnan(arr[start:stop])
        with np.errstate(invalid="ignore", divide="ignore"):
            res = np.where((filled >= 2) & ~nan_cur, le / filled, np.nan)
        out[start:stop] = res
    return pd.Series(out, index=s.index)


def make_functions(index: pd.Index) -> dict[str, Callable[..., Any]]:
    def ma(x, w=244):
        return _as_series(x, index).rolling(window_to_rows(w), min_periods=2).mean()

    def ema(x, w=244):
        return _as_series(x, index).ewm(span=window_to_rows(w), adjust=False).mean()

    def std(x, w=244):
        return _as_series(x, index).rolling(window_to_rows(w), min_periods=2).std()

    def zscore(x, w="3y"):
        s = _as_series(x, index)
        rows = window_to_rows(w)
        mu = s.rolling(rows, min_periods=2).mean()
        sd = s.rolling(rows, min_periods=2).std()
        return (s - mu) / sd.replace(0, np.nan)

    def percentile(x, w="10y"):
        return _rolling_pct_rank(_as_series(x, index), window_to_rows(w))

    def quantile(x, q=0.5, w="10y"):
        s = _as_series(x, index)
        rows = window_to_rows(w)
        if rows is None:
            rows = max(len(s), 1)
        return s.rolling(rows, min_periods=2).quantile(float(q))

    def pct_change(x, n=1):
        s = _as_series(x, index)
        return s / s.shift(window_to_rows(n) or 1) - 1.0

    def diff(x, n=1):
        s = _as_series(x, index)
        return s.diff(window_to_rows(n) or 1)

    def shift(x, n=1):
        s = _as_series(x, index)
        return s.shift(window_to_rows(n) or 1)

    def log(x):
        s = _as_series(x, index)
        return np.log(s.where(s > 0))

    def sqrt(x):
        return np.sqrt(_as_series(x, index).clip(lower=0))

    def abs_(x):
        return _as_series(x, index).abs()

    def min_(a, b):
        return np.minimum(_as_series(a, index), _as_series(b, index))

    def max_(a, b):
        return np.maximum(_as_series(a, index), _as_series(b, index))

    return {
        "ma": ma,
        "ema": ema,
        "std": std,
        "zscore": zscore,
        "percentile": percentile,
        "quantile": quantile,
        "pct_change": pct_change,
        "diff": diff,
        "shift": shift,
        "log": log,
        "sqrt": sqrt,
        "abs": abs_,
        "min": min_,
        "max": max_,
    }


FUNCTION_DOCS: dict[str, str] = {
    "ma(x, w)": "移动平均，w 可写 244 或 1y",
    "ema(x, w)": "指数移动平均",
    "std(x, w)": "滚动标准差",
    "zscore(x, w)": "(x - 均值) / 标准差，看偏离程度",
    "percentile(x, w)": "当前值在窗口内的分位（0~1），任意时点都算",
    "quantile(x, q, w)": "窗口内的 q 分位值（画分位带用）",
    "pct_change(x, n)": "n 日变化率",
    "diff(x, n)": "n 日差分",
    "shift(x, n)": "向后平移 n 期",
    "log(x) / sqrt(x) / abs(x)": "逐元素数学函数",
    "min(a, b) / max(a, b)": "逐元素取小/取大",
}

_ALLOWED_ATTRS = set(make_functions(pd.Index([], dtype="datetime64[ns]")).keys())


def _eval_node(node: ast.AST, frame: pd.DataFrame, funcs: dict, index: pd.Index) -> Any:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, frame, funcs, index)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float, str)) and not isinstance(
            node.value, bool
        ):
            return node.value
        raise ExprError(f"不支持的常量: {node.value!r}")
    if isinstance(node, ast.Name):
        name = node.id
        if name not in frame.columns:
            raise ExprError(f"未知变量: {name}（可用：{', '.join(sorted(frame.columns))}）")
        return frame[name].astype("float64")
    if isinstance(node, ast.UnaryOp):
        v = _eval_node(node.operand, frame, funcs, index)
        if isinstance(node.op, ast.USub):
            return -_as_series(v, index)
        if isinstance(node.op, ast.UAdd):
            return _as_series(v, index)
        raise ExprError("不支持的一元运算")
    if isinstance(node, ast.BinOp):
        left = _as_series(_eval_node(node.left, frame, funcs, index), index)
        right = _as_series(_eval_node(node.right, frame, funcs, index), index)
        op = node.op
        with np.errstate(divide="ignore", invalid="ignore"):
            if isinstance(op, ast.Add):
                return left + right
            if isinstance(op, ast.Sub):
                return left - right
            if isinstance(op, ast.Mult):
                return left * right
            if isinstance(op, ast.Div):
                return left / right.replace(0, np.nan)
            if isinstance(op, ast.Pow):
                return left ** right
        raise ExprError("不支持的运算符")
    if isinstance(node, ast.Attribute):
        # 别名写法：pe.ma(244) -> ma(pe, 244) 在 Call 里处理
        raise ExprError("函数调用需带括号，如 pe.ma(244)")
    if isinstance(node, ast.Call):
        fname, args = _resolve_call(node, frame, funcs, index)
        return funcs[fname](*args)
    raise ExprError(f"不支持的语法: {type(node).__name__}")


def _resolve_call(
    node: ast.Call, frame: pd.DataFrame, funcs: dict, index: pd.Index
) -> tuple[str, list]:
    if node.keywords:
        raise ExprError("不支持关键字参数")
    if any(isinstance(a, ast.Starred) for a in node.args):
        raise ExprError("不支持 *args")
    if isinstance(node.func, ast.Attribute):
        base = node.func.value
        if not isinstance(base, ast.Name):
            raise ExprError("属性调用只支持「变量.函数(...)」")
        fname = node.func.attr
        if fname not in _ALLOWED_ATTRS:
            raise ExprError(f"未知函数: {fname}")
        if base.id not in frame.columns:
            raise ExprError(f"未知变量: {base.id}")
        args = [frame[base.id].astype("float64")]
    elif isinstance(node.func, ast.Name):
        fname = node.func.id
        if fname not in _ALLOWED_ATTRS:
            raise ExprError(f"未知函数: {fname}")
        args = []
    else:
        raise ExprError("不支持的函数调用形式")
    for a in node.args:
        args.append(_eval_node(a, frame, funcs, index))
    return fname, args


def evaluate(expr: str, frame: pd.DataFrame) -> pd.Series:
    """对整条序列求值，返回与 frame 索引对齐的 Series。"""
    if frame is None or len(frame) == 0:
        raise ExprError("没有可用数据")
    index = frame.index
    funcs = make_functions(index)
    src = normalize(expr)
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError as e:
        raise ExprError(f"表达式语法错误: {e.msg}") from e
    try:
        result = _eval_node(tree, frame, funcs, index)
    except ExprError:
        raise
    except ZeroDivisionError as e:
        raise ExprError("除零") from e
    except Exception as e:  # noqa: BLE001
        raise ExprError(f"计算失败: {e}") from e
    out = _as_series(result, index)
    return out.replace([np.inf, -np.inf], np.nan)


def percentile_at(
    series: pd.Series, as_of: Any, window: int | None
) -> dict[str, Any]:
    """站在 as_of 这一天，看它前面 window 根（含当日）的滚动分位。"""
    if series is None or len(series) == 0:
        return {"ok": False, "error": "空序列"}
    cursor_ts = pd.Timestamp(as_of)
    upto = series.loc[:cursor_ts]
    if len(upto) == 0:
        return {"ok": False, "error": "该日期之前没有数据"}
    # 官方历史 PE 在早年是稀疏的（只有部分交易日有值）。
    # 观察时点落在一个没有值的日子时，取「不晚于它的最后一个有效值」，并把实际取数日如实返回。
    valid_upto = upto.dropna()
    if len(valid_upto) == 0:
        return {"ok": False, "error": "该日期之前没有有效数据"}
    cur = valid_upto.iloc[-1]
    value_date = valid_upto.index[-1]
    win = upto.loc[:value_date]
    win = win if window is None else win.iloc[-int(window) :]
    values = win.dropna()
    if len(values) < 2:
        return {"ok": False, "error": "样本不足（窗口内不足 2 个有效值）"}
    pct = float((values <= cur).mean())
    return {
        "ok": True,
        "date": pd.Timestamp(value_date).strftime("%Y-%m-%d"),
        "cursor": cursor_ts.strftime("%Y-%m-%d"),
        "value": float(cur),
        "percentile": pct,
        "window_start": pd.Timestamp(values.index[0]).strftime("%Y-%m-%d"),
        "window_days": int(len(values)),
        "min": float(values.min()),
        "max": float(values.max()),
        "median": float(values.median()),
    }
