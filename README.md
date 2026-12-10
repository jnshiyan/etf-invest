# 指数估值工作台（etfinvest）

一个本地跑的指数 / ETF 估值分析工具。差异点只有两个，但都是市面上 App 给不了的：

1. **指标自由**：不写死 PE、PB、30% 分位，而是自己写表达式 —— `(pe + pb) / 2`、`1 / pe - bond_yield`、`pe.zscore(3y)` 都行。
2. **任意时点**：把光标拖到 2019-06-03，右侧立刻给出「**那一刻**往前 10 年」的分位，不是只能站在今天回看。

架构：**一个 Python 进程 + 一个 DuckDB 文件 + 一段内嵌前端**。备份就是复制 `data/market.duckdb`。

## 仓库

| 角色 | 地址 |
| --- | --- |
| 交付主库（内网 GitLab） | `http://10.20.24.156/shizm/etf-invest.git` |
| 公开副本（GitHub） | `https://github.com/jnshiyan/etf-invest.git` |

为什么是两个：LoopForge 平台的 agent 全部跑在 156 的内网沙箱里，那台机器没有外网
（实测 `curl https://github.com` 返回 000），所以交付链（分支/合并/自动部署）必须走 GitLab。
GitHub 只是公开副本，由本机定时任务镜像推送：

```bash
python scripts/mirror-github.py            # 手动同步一次
python scripts/mirror-github.py --status   # 只看两边差多少
```

本机已装计划任务 `etf-invest-mirror-github`，每 5 分钟把 GitLab `main` 推到 GitHub `main`，
日志在 `.mirror/mirror.log`。GitHub 侧被改动过（非快进）时脚本会报错停下，不会强推，
需要人工判断后加 `--force`。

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

## 一屏看什么

页面按「结论 → 口径 → 数字 → 图」四层排，第二屏才是工具：

1. **三个徽标**：量能 / 估值 / 盈利。点开任何一个都会展开它的口径（`caliber`），
   结论和算法一起显示——这不是投资建议，是读数。
2. **四个口径 tab**：市盈率(PE) / 市净率(PB) / 市销率(PS) / 股息率(DIV)。
   没有数据源的口径直接禁用并写明原因，不摆点了没反应的 tab。
3. **三格数字**：当前值（带更新日期）/ 近 5 年百分位 / 成立以来百分位，各配一条 0~100 的五档色条。
4. **一张图**：上价格、下当前口径，五档分位线逐条进图例。
   原来的「图表区间 / 分位窗口 / 观察时点 / 多指标 / 自定义表达式 / 成分股 / 采集日志」
   全部收在「深入分析」折叠区里，功能一个没删。

进来就落在**最新交易日**：观察时点＝当前区间最后一天，改区间时越界会自动拉回最新。
观察时点一律按 `YYYY-MM-DD` 显示与输入（`2026/12/3`、`20261201` 也认，会归一化；
超出数据范围的日期夹到边界，乱写回滚到上一个值）。

### 徽标到底怎么算的

| 徽标 | 算法 | 阈值 | 措辞为什么这么保守 |
|---|---|---|---|
| 估值 偏低/适中/偏高 | 当前值在滚动窗口内的分位 | <30% / >70% | 就是分位，不必包装 |
| 量能 偏冷/常态/活跃 | 成交额（点位×成交量）20 日均值的滚动分位 | 同上 | 没有资金流数据，不叫「资金火热」 |
| ROE 走高/走平/走低 | ROE 相对 244 个交易日前的变化 | ±0.5 个百分点 | 是已实现变化，不是一致预期「增速」 |

### 图表为什么长这样（可读性踩过的坑）

- **只留两条 Y 轴**（价格 + 当前口径）。多指标对比时次要指标各按自身量纲铺满、用虚线区分，
  不再靠「看起来一样高」误导人。
- **分位线不再是三条低透明虚线**：p20/p40/p60/p80 各自一种颜色、逐条进图例、悬停逐条可读。
- **价格轴防脏点**：相邻日 |涨跌| >50% 的点断开连线（红三角标记），避免一个 18 倍跳变把正常区间压成一条线。
- **网格只留极淡水平线**，不跟分位线抢注意力。

## 数据来源

| 数据 | 源 | 粒度 | 说明 |
|---|---|---|---|
| 指数日线 + 官方 PE_TTM | 中证指数官网 `perf/index-perf` | 日频 | 一次可取全历史 |
| 成分股 + 权重 | 中证官网 `closeweight.xls` | 月末快照 | 带权重，直接给前 10 大 |
| PB / PE 历史 | 蛋卷 `index_eva/*_history` | 周频 | PE 用官方日频优先 |
| ROE 历史 | 蛋卷 `index_eva/roe_history` | 周频 | 有官方序列就用，不再 PB/PE 反推 |
| 估值快照（PB / PE / ROE / 股息率） | 蛋卷 `index_eva/detail` | 当前值 | 快照是「最新锚点」 |
| 市销率 PS | — | — | **没有任何可用源**，UI 里禁用该 tab |
| 10Y 国债收益率 | 中国货币网 | 日频 | **单次限 1 个月且易 403**，见下 |
| 日线兜底 | 新浪 `getKLineData` | 日频 | 只有近 ~4 年，给中证官网没有的深证系用 |

派生规则：

- `PB_日 = PB_周锚 × close_日 / close_周锚`（净资产按季度变动，周内估值变化全来自价格）
- `dividend_yield_est = 每股分红 / 点位`（**模型假设**，所以单列一个 `_est` 变量，原始 `dividend_yield` 只保留源里真有的点）
- `roe`：优先蛋卷 `roe_history`；没有该序列时退回 `pb / pe`（口径已在 UI 注明）
- 估值锚点：`index_valuation_weekly` 里最后一天就是锚点，之后的日频值都是按点位外推的。
  `meta.valuation_last_date` / `meta.valuation_stale_days` 把这件事显式暴露出来，
  超 7 天 UI 会标黄、超 30 天标红。

已知缺口（不掩盖）：

- 中证官网没有公开的「指数目录」接口 → 内置精选清单 + 手填代码自动校验
- 中证官网无 PE 的指数（如深证系）→ 新浪兜底，只有近 4 年
- 10Y 国债历史：货币网单次只能查 1 个月且频繁 403。`python -m etfinvest macro --months 13` 失败时，
  用手工 CSV 兜底：`python -m etfinvest macro --csv path/to/bond_yield.csv`（`date,value`，值写 1.83 或 0.0183 都认）。
  缺数据时「股债利差」在 UI 里直接标不可用
- **PB 覆盖 23/44，PE 覆盖 44/44**：蛋卷不覆盖的指数（上证指数、800 行业系列、多数主题指数、中证A500）只有官方 PE，
  `(pe+pb)/2` 这类组合指标会明确提示「缺少 pb 数据」，不会瞎算
- **PS 一律不可用**：蛋卷没有 `ps_history`，`detail` 里的 `ps` 恒为 null。参考 App 有 PS 是它自有数据面，
  这里宁可禁用也不拿 PE×PB 造一个

## 安全

- 静态页兜底路由只服务 `web/dist` 内的文件：`resolve()` 之后做 `is_relative_to(root)` 判定，
  `/C:%5CWindows%5Cwin.ini`、`/..%2f..%2fpyproject.toml` 一律 404。
- CORS 只放行本机来源（`localhost` / `127.0.0.1` / `[::1]`）。原来 `allow_origins=["*"]`
  加上上面的兜底路由，等于把整台机器的读取权交给任意网页。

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
`GET /api/indices/{code}/overview?metric=pe|pb|ps|dividend&window=5y&range=all` ← 首屏一屏一请求
`GET /api/indices/{code}/series?expressions=pe,(pe+pb)/2&window=10y&start=&end&bands=3|5|0`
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
tests/         87 个单测（表达式安全边界、重锚数学、结论层、API 冒烟）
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

## 容器部署（测试环境）

镜像里没有 Node：前端产物 `web/dist` 随仓库提交，改了前端要本地 `npm run build` 再构建镜像。

```bash
docker compose up -d --build               # http://<host>:8848
docker compose run --rm seed               # 首次灌数据，约 2~4 分钟，容器需要能出网
docker compose logs -f web
```

DuckDB 落在命名卷 `etf-data` 上，端口用 `ETFINVEST_PUBLISH` 改（默认 8848）。
备份就是备份那个卷：`docker run --rm -v etf-data:/data -v $PWD:/out alpine tar czf /out/etf-data.tgz -C /data .`

## 自动上线（156 测试环境）

`main` 是上线分支：只要 `main` 上有新提交，156 上的 `/etc/cron.d/etf-auto-deploy` 会在一分钟内
调用 `scripts/auto-deploy.sh` 重建镜像并重启容器（端口 18848）。

部署完成后用 `curl -s http://10.20.24.156:18848/api/health` 检查返回的 `version`（应等于仓库 `VERSION` 文件内容）与 `commit`（应与 main HEAD 前 12 位一致），确认新代码确实已上线。

```bash
./scripts/auto-deploy.sh --status    # 看远端 main / 已部署提交 / 上次失败
./scripts/auto-deploy.sh --force     # 忽略状态，强制重新部署当前 origin/main
tail -f .auto-deploy/deploy.log      # 部署日志（失败会自动回滚到上一个可用提交）
```

安装/更新定时任务（在 156 上，只需一次）：

```bash
cp deploy/etf-auto-deploy.cron /etc/cron.d/etf-auto-deploy && chmod 644 /etc/cron.d/etf-auto-deploy
```
