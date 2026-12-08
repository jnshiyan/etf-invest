# 实施计划（逐项完成）

架构已定：**Python 单进程（FastAPI）+ DuckDB 单文件 + 内嵌 Vue3/ECharts 前端**。
启动 `python -m etfinvest serve`，状态只有一个 `data/market.duckdb`。

## 任务清单

| # | 任务 | 产出 | 状态 |
|---|---|---|---|
| T1 | 工程骨架、依赖、文档 | `pyproject.toml` / `docs/*` | ✅ |
| T2 | 存储层：DuckDB schema + upsert + 连接管理 | `etfinvest/store/` | ✅ |
| T3 | 数据源适配：中证官网（日线+PE+成分权重）、蛋卷（PB/PE 周频+快照）、新浪（日线兜底）、货币网（10Y 国债） | `etfinvest/providers/` | ✅ |
| T4 | 指标表达式引擎（AST 白名单，非 eval）+ 内置模板 | `etfinvest/indicators/` | ✅ |
| T5 | 序列服务：PB 日频重锚、任意时点滚动分位、分位带 | `etfinvest/service/series.py` | ✅ |
| T6 | HTTP API（指数库/序列/分位/成分/同步/自定义指标） | `etfinvest/api/` | ✅ |
| T7 | 前端：指数库、详情图（可拖观察时点）、指标编辑器、成分表 | `web/` | ✅ |
| T8 | CLI：`seed` / `sync` / `serve` + 采集日志 | `etfinvest/__main__.py` | ✅ |
| T9 | 测试：表达式、分位、派生、API 冒烟 | `tests/` | ✅ |
| T10 | 联调：真实数据落库 + 端到端跑通 | `data/market.duckdb` | ✅ |

## 关键设计

1. **指标不写死**：用户输入表达式，后端 AST 白名单求值。
   内置变量 `close open high low volume pe pb dividend_yield roe bond_yield cons_count`，
   函数 `ma ema std zscore percentile quantile pct_change rank shift abs log sqrt`。
   例：`(pe+pb)/2`、`1/pe - bond_yield`、`pe.percentile(10y)`、`pe.quantile(0.7,10y)`。
2. **任意时点**：滚动分位是序列上的一个属性，每个日期都有值。前端拖动光标只是读那一格，
   所以"站在 2019-06-03 看近 10 年分位"与"站在今天看近 10 年"完全同源。
3. **PB 日频化**：蛋卷只给周频 PB。BPS 按季度变动，周内几乎不变，
   故 `PB_日 = PB_周锚 × close_日 / close_周锚`，误差远小于直接取周频。
4. **不伪造数据**：源里没有的（如某些深证指数 PE、国债收益率历史缺口）标 `coverage` 并降级展示。

## 数据覆盖现状（实测）

见 `docs/data-sources.md`。摘要：43 个指数入库、日线 18.9 万行、PE 全覆盖、PB 覆盖 23/43（其余源里就没有）、
成分权重 40/43、10Y 国债当前为 0（货币网限流，已留 CSV 导入通道）。

## 验收记录

- `python -m pytest -q` → 50 passed
- `python -m etfinvest seed` → 43 个指数入库（44 个内置，1 个两源皆无）
- 浏览器端验证：悬停/点击设定观察时点 → 卡片即时给出「该时点近 N 年分位」；切换分位窗口 3Y 后样本数由 2440 变 732；
  自定义表达式 `pe.percentile(10y) - pb.percentile(10y)` 可保存为 chip 并上卡片；缺 PB 的指数明确提示、不伪造。
