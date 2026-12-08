# 指数估值工作台（etfinvest）

一个本地跑的指数 / ETF 估值分析工具。差异点只有两个，但都是市面上 App 给不了的：

1. **指标自由**：不写死 PE、PB、30% 分位，而是自己写表达式 —— `(pe + pb) / 2`、`1 / pe - bond_yield`、`pe.zscore(3y)` 都行。
2. **任意时点**：把光标拖到 2019-06-03，右侧立刻给出「**那一刻**往前 10 年」的分位，不是只能站在今天回看。

架构：**一个 Python 进程 + 一个 DuckDB 文件 + 一段内嵌前端**。备份就是复制 `data/market.duckdb`。

## 快速开始

```bash
# 1) 后端依赖
pip install -e .

# 2) 前端（只构建一次；运行时不需 Node）
cd web && npm install && npm run build && cd ..

# 3) 首次同步数据（约 2~4 分钟，44 个指数）
python -m etfinvest seed

# 4) 启动
python -m etfinvest serve          # http://127.0.0.1:8848
```

数据不到的地方宁可标"不可用"，不外推、不编造。同步情况随时用 `python -m etfinvest status` 查。

## 指标表达式

内置变量：`close open high low volume pe pb dividend_yield dividend_yield_est roe bond_yield cons_count`

函数：

| 写法 | 含义 |
|---|---|
| `ma(x, w)` | 移动平均，`w` 可写 `244` 或 `1y` |
| `percentile(x, w)` | 当前值在**滚动窗口**内的分位（0~1）—— 每个时点都有值，这就是"任意时点"的来源 |
| `quantile(x, q, w)` | 窗口内 q 分位值（画分位带） |
| `zscore(x, w)` | 偏离度（几个标准差） |
| `pct_change(x, n)` / `diff` / `shift` | 变化率 / 差分 / 平移 |
| `std ema log sqrt abs min max` | 常规数学 |

窗口单位：`d`（交易日）、`w`（周）、`m`（月）、`y`（年，244 日），或直接写数字。

例子：

```
(pe + pb) / 2                 # 综合估值
1 / pe - bond_yield           # 股债利差
dividend_yield_est - bond_yield
pe / pe.ma(1y)                # 相对一年均线
pe.percentile(10y)            # PE 的滚动 10 年分位曲线
pe.percentile(10y) - pb.percentile(10y)   # 盈利端与资产端的估值分歧
```

求值方式是 **AST 白名单**（不是 `eval`）：只允许四则运算、变量、白名单函数，其它一律拒绝。

## 数据来源

| 数据 | 源 | 粒度 | 说明 |
|---|---|---|---|
| 指数日线 + 官方 PE_TTM | 中证指数官网 `perf/index-perf` | 日频 | 一次可取全历史 |
| 成分股 + 权重 | 中证官网 `closeweight.xls` | 月末快照 | 带权重，直接给前 10 大 |
| PB / PE 历史 | 蛋卷 `index_eva/*_history` | 周频 | PE 用官方日频优先 |
| 估值快照（ROE / 股息率） | 蛋卷 `index_eva/detail` | 当前值 | |
| 10Y 国债收益率 | 中国货币网 | 日频 | **单次限 1 个月且易 403**，见下 |
| 日线兜底 | 新浪 `getKLineData` | 日频 | 只有近 ~4 年，给中证官网没有的深证系用 |

派生规则：

- `PB_日 = PB_周锚 × close_日 / close_周锚`（净资产按季度变动，周内估值变化全来自价格）
- `dividend_yield_est = 每股分红 / 点位`（**模型假设**，所以单列一个 `_est` 变量，原始 `dividend_yield` 只保留源里真有的点）
- `roe = pb / pe`

已知缺口（不掩盖）：

- 中证官网没有公开的「指数目录」接口 → 内置精选清单 + 手填代码自动校验
- 中证官网无 PE 的指数（如深证系）→ 新浪兜底，只有近 4 年
- 10Y 国债历史：货币网单次只能查 1 个月且频繁 403。`python -m etfinvest macro --months 13` 失败时，
  用手工 CSV 兜底：`python -m etfinvest macro --csv path/to/bond_yield.csv`（`date,value`，值写 1.83 或 0.0183 都认）。
  缺数据时「股债利差」在 UI 里直接标不可用
- **PB 覆盖 23/43**：蛋卷不覆盖的指数（上证指数、800 行业系列、多数主题指数）只有官方 PE，
  `(pe+pb)/2` 这类组合指标会明确提示「缺少 pb 数据」，不会瞎算

## 常用命令

```bash
python -m etfinvest serve                     # 起服务（前端 + API 同端口）
python -m etfinvest seed                      # 同步全部内置指数
python -m etfinvest sync 000300 000905        # 同步指定指数
python -m etfinvest add 931151                # 新增一个代码
python -m etfinvest macro --months 13         # 补 10Y 国债收益率
python -m etfinvest status                    # 库里有什么
```

**注意**：DuckDB 同一时刻只能有一个进程写。服务开着时，CLI 的同步命令会报"文件被占用"——同步请用页面上的按钮（`/api/sync/index/{code}`）或先停服务。

## API

`GET /api/health` · `GET /api/catalog` · `GET /api/indices?q=`
`GET /api/indices/{code}/series?expressions=pe,(pe+pb)/2&window=10y&start=&end=&bands=`
`GET /api/indices/{code}/snapshot?expressions=...&as_of=2019-06-03&window=10y`
`GET /api/indices/{code}/percentile?expression=pe&as_of=&window=`
`GET /api/indices/{code}/constituents?limit=10`
`GET|POST|DELETE /api/indicators` · `POST /api/sync/index/{code}` · `POST /api/sync/all` · `POST /api/sync/macro`
`GET /api/sync/runs` · `GET /api/macro/bond-yield`

交互式文档：`http://127.0.0.1:8848/docs`

## 目录

```
src/etfinvest/
  providers/   中证 / 蛋卷 / 新浪 / 货币网
  store/       DuckDB schema + upsert
  indicators/  表达式引擎（AST 白名单）+ 内置模板
  service/     序列派生（PB 重锚）+ 采集编排
  api/         FastAPI 路由 + 静态托管
  __main__.py  CLI
web/           Vue3 + Vite + ECharts
tests/         50 个单测（表达式安全边界、重锚数学、API 冒烟）
docs/          设计说明与数据源实测记录
```

## 开发

```bash
# 前端热更新（代理 /api 到 8848）
cd web && npm run dev

# 测试
python -m pytest -q
```

环境变量：`ETFINVEST_DB`（db 路径）、`ETFINVEST_DATA`、`ETFINVEST_PORT`、`ETFINVEST_HOST`、`ETFINVEST_STATIC`、`ETFINVEST_HTTP_TIMEOUT`。
外网抓取走系统代理（`HTTPS_PROXY`），接口被代理拦的源会自动降级并写进采集日志。
