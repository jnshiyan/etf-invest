CREATE TABLE IF NOT EXISTS index_meta (
  code            VARCHAR PRIMARY KEY,
  name            VARCHAR,
  name_all        VARCHAR,
  market          VARCHAR,      -- SH / SZ / CSI
  category        VARCHAR,      -- 宽基 / 行业 / 主题 / 策略 / 其他
  danjuan_code    VARCHAR,
  has_pe          BOOLEAN DEFAULT FALSE,
  has_pb          BOOLEAN DEFAULT FALSE,
  has_constituents BOOLEAN DEFAULT FALSE,
  first_date      DATE,
  last_date       DATE,
  note            VARCHAR,
  updated_at      TIMESTAMP
);

-- 中证官网日频行情 + 官方滚动 PE_TTM
CREATE TABLE IF NOT EXISTS index_daily (
  code        VARCHAR,
  date        DATE,
  open        DOUBLE,
  high        DOUBLE,
  low         DOUBLE,
  close       DOUBLE,
  volume      DOUBLE,
  amount      DOUBLE,
  pe_ttm      DOUBLE,
  cons_count  DOUBLE,
  source      VARCHAR,
  PRIMARY KEY (code, date)
);

-- 蛋卷周频估值序列（原始值，不做日频化；日频在查询层按价格重锚派生）
CREATE TABLE IF NOT EXISTS index_valuation_weekly (
  code            VARCHAR,
  date            DATE,
  pe              DOUBLE,
  pb              DOUBLE,
  ps              DOUBLE,
  dividend_yield  DOUBLE,
  roe             DOUBLE,
  source          VARCHAR,
  -- history = 周频历史点；snapshot = 同步当天的估值快照（它才是最新的锚点）
  source_detail   VARCHAR,
  PRIMARY KEY (code, date)
);

-- 宏观：10Y 国债收益率
CREATE TABLE IF NOT EXISTS macro_daily (
  date            DATE PRIMARY KEY,
  bond_yield_10y  DOUBLE,
  source          VARCHAR
);

-- 成分股（月末快照）
CREATE TABLE IF NOT EXISTS index_constituent (
  code        VARCHAR,
  as_of       DATE,
  stock_code  VARCHAR,
  stock_name  VARCHAR,
  exchange    VARCHAR,
  weight      DOUBLE,
  PRIMARY KEY (code, as_of, stock_code)
);

-- 指标定义（内置 + 自定义）
CREATE TABLE IF NOT EXISTS indicator_def (
  id          VARCHAR PRIMARY KEY,
  name        VARCHAR,
  expression  VARCHAR,
  description VARCHAR,
  is_builtin  BOOLEAN DEFAULT FALSE,
  sort_order  INTEGER DEFAULT 100,
  created_at  TIMESTAMP
);

-- 采集日志
CREATE TABLE IF NOT EXISTS sync_run (
  id          VARCHAR PRIMARY KEY,
  kind        VARCHAR,
  target      VARCHAR,
  started_at  TIMESTAMP,
  finished_at TIMESTAMP,
  rows        BIGINT DEFAULT 0,
  status      VARCHAR,
  message     VARCHAR
);
