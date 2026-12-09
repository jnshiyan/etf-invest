# 数据源实测记录

本机（2026-12-08，走 http://127.0.0.1:7890 代理）逐条实测。

## 可用

| 用途 | 源 | 请求 | 粒度 | 备注 |
|---|---|---|---|---|
| 指数日线 + 官方 PE_TTM + 样本数 | 中证指数官网 | `GET https://www.csindex.com.cn/csindex-home/perf/index-perf?indexCode=000300&startDate=20041231&endDate=20261208` | 日频 | 一次可取全历史（沪深300 5326 行）。返回 `tradeDate,open,high,low,close,tradingVol,tradingValue,consNumber,peg(=PE_TTM)`,`indexNameCn`。需带 `Referer: https://www.csindex.com.cn/` |
| 成分股权重 | 中证官网 OSS | `GET https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/autofile/closeweight/000300closeweight.xls` | 月末快照 | 72KB OLE2 xls，`xlrd` 读；列为 日期/指数代码/成分代码/名称/交易所/权重(%)。**带权重**，直接给前 10 大 |
| PE/PB 历史序列 | 蛋卷 | `GET https://danjuanfunds.com/djapi/index_eva/{pe_history,pb_history}/SH000300?day=all` | **周频**，2016-12 起 516 点 | 需带 UA+Referer；`day` 只认 `all`，其它值报 999001 |
| 估值快照（PE/PB/分位/ROE/股息率/国债收益率） | 蛋卷 | `GET https://danjuanfunds.com/djapi/index_eva/detail/SH000300` | 当前值 | `yeild`=股息率，`bond_yeild`=国债收益率（值可疑，仅做兜底） |
| 指数日线兜底 | 新浪 | `GET https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData?symbol=sh000300&scale=240&ma=no&datalen=1023` | 日频 | 单次最多 ~1023 根，只适用于增量补最新 |
| 10Y 国债收益率 | 中国货币网 | `GET https://www.chinamoney.com.cn/ags/ms/cm-u-bk-currency/ClsYldCurvHis?bondType=CYCC000&startDate=..&endDate=..` | 日频 | **单次只能查 1 个月**，且频发 403（需 `sleep ~1.2s`）。返回按（日期×期限）平铺，筛 `yearTermStr=="10"` 取 10 年期 |

## 不可用 / 受限

- 东财 `push2his.eastmoney.com`：代理直接掐断连接（akshare 东财系接口全废）
- 腾讯 `web.ifzq.gtimg.cn`：WAF 501
- 网易 `quotes.money.163.com/service/chddata.html`：502
- 中债 `yield.chinabond.com.cn/cbweb-mn/yc/searchYc`：返回 `[]`（参数/会话未过），放弃
- 蛋卷 `index_eva/index_list`、`pe_history?day=1y` 等：需登录或仅支持 `all`
- 中证 `csindex-home/index/indexList` / `index-detail` / `weight/top10`：404（官网路由为动态拼装，未找到公开列表接口）

→ 结论：**指数目录用内置精选清单 + 允许手填代码**（代码有效性由 `index-perf` 实测校验），不去爬目录接口。

## 由此确定的降级策略

| 缺口 | 处理 |
|---|---|
| 深证系/部分策略指数无官方 PE | 用蛋卷周频 PE 价格重锚，`meta.pe_source` 标注 |
| PB 只有周频 | 价格重锚成日频，`meta.pb_source` 标注 `danjuan_weekly_reanchored` |
| 10Y 国债历史短 | 货币网逐月回补（限速），失败即止；`macro` 覆盖区间在 UI 里显示，股债利差按可用区间计算 |
| 成分股只有月末快照 | 存 `as_of`，UI 显示"截至 YYYY-MM-DD" |

## 首轮全量同步结果（43 个指数入库，加中证A500 后 44 个）

| 项 | 结果 |
|---|---|
| 指数数 | 43（内置清单 44 个，930705 两个源都拉不到，直接不入库） |
| 日线总行数 | 188,990 |
| PE 可用 | 43 / 43（中证官方日频优先） |
| **PB 可用** | **23 / 43** |
| 成分股权重 | 40 / 43（深证系 4 个官方无权重文件） |
| 10Y 国债 | **0**（货币网持续 403，见下） |

**PB 缺失的 20 个**（蛋卷不覆盖这些指数，且中证官网只给 PE）：
`000001 上证指数`、`000009 上证380`、`000928~000937`（800 行业系列）、`000985 中证全指`、`930653 CS食品饮`、`930955 红利低波100`、`930997 新能源车`、`931052 国信价值`、`931071 人工智能`、`931151 光伏产业`、`931152 CS创新药`、`931643 科创创业50`、`932000 中证2000`

对这批指数：`(pe+pb)/2` 之类的组合指标会明确显示"该指数缺少 pb 数据"，PB 依赖的 chip 变暗；
PE 系指标（含 `1/pe`、`pe.percentile`）照常可用。**不伪造 PB。**

**深证系 4 个**（399001 / 399006 / 399324 / 399330）：中证官网无数据，走新浪兜底，只有 2022-09 起 1023 根日线，
`index_meta.note` 已标注。

## 10Y 国债：目前拿不到，留了三条路

1. 货币网 `ClsYldCurvHis` 单次只能查 1 个月，且本机 IP 一小时内多次请求即 **403**
   （`sleep 8s` + 连续 3 次 403 自动停止，代码已做）
2. `python -m etfinvest macro --months 13` 过段时间再试（限流会恢复）
3. **逃生通道**：`python -m etfinvest macro --csv data/bond_yield.csv`，格式 `date,value`
   （value 写 `1.83` 或 `0.0183` 都认，>1 自动按百分比折算）

国债数据缺失时：`bond_yield` 全为空 → 股债利差 / 股息率-国债在 UI 里直接标"不可用"，其余指标不受影响。


## 估值源探针（2026-12-08 实测，`python tools/probe_valuation.py`）

| 候选 | 结果 |
|---|---|
| 蛋卷 `pb_history?day=all` | **可用**。000300：517 点，2016-12-07 → **2026-12-07**，中位步长 7 天（周频） |
| 蛋卷 `pb_history?day=5y` | 可用（259 点） |
| 蛋卷 `pb_history?day=1y` | **报「没有数据」**，别用这个参数 |
| 蛋卷 `pe_history` | 同上，到 2026-12-07 |
| 蛋卷 `roe_history` | **可用**。366 点，到 2026-12-07 → ROE 用官方序列，不再 PB/PE 反推 |
| 蛋卷 `ps_history` / `yeild_history` | 不可用（返回空，`detail.ps` 恒为 null） |
| 蛋卷 `detail` | 可用。`ts=2026-12-07 16:00`，含 `pe/pb/yeild/roe` + `pb_percentile/pe_percentile` |
| 中证 `perf/index-perf`（000510） | **可用**。709 行（2024-01 起），末点 2026-12-08，PE 14.37 |
| 中证 `perf/index-perf`（无 startDate） | 返回 `Parameter Errors`，必须带 `startDate`/`endDate` |
| 中证A500 `000510` 在蛋卷 | **无覆盖**（pe/pb/roe/detail 全部空）→ 只有官方 PE，PB/PS 禁用 |

结论：

1. **PB 不是「停在 2026-08」**：周频历史本身到最新交易日，DB 里 `index_valuation_weekly`
   的最后一行就是锚点。真正需要暴露的是「锚点之后是外推」，已用
   `meta.valuation_last_date` / `valuation_stale_days` 做进接口与 UI。
2. **PS 没有源**，UI 禁用，不做估算。
3. **股息率只有快照**（`detail.yeild`），没有历史序列 → 只能快照累积 + 按点位重锚，UI 必须标快照日期。
4. **000510 走官方日频 PE**，与参考 App 的 15.60 有差异属正常：官方口径是滚动 PE_TTM，
   对端口径不明，这里只认官方值。
