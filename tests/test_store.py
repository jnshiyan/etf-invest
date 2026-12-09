"""库结构：老库要能无损升级到带 ps / source_detail 的新结构。"""
from __future__ import annotations

import duckdb

from etfinvest.store.db import Database


OLD_WEEKLY = """
CREATE TABLE index_valuation_weekly (
  code VARCHAR,
  date DATE,
  pe DOUBLE,
  pb DOUBLE,
  dividend_yield DOUBLE,
  roe DOUBLE,
  source VARCHAR,
  PRIMARY KEY (code, date)
)
"""


def test_migration_adds_columns_and_keeps_rows(tmp_path):
    path = tmp_path / "old.duckdb"
    con = duckdb.connect(str(path))
    con.execute(OLD_WEEKLY)
    con.execute(
        "INSERT INTO index_valuation_weekly VALUES ('000300', '2020-01-01', 10.0, 1.2, 0.03, 0.1, 'danjuan')"
    )
    con.close()

    db = Database(path)
    cols = db.query("PRAGMA table_info('index_valuation_weekly')")["name"].tolist()
    assert "ps" in cols
    assert "source_detail" in cols
    rows = db.query("SELECT code, pe, pb, ps FROM index_valuation_weekly")
    assert len(rows) == 1
    assert float(rows["pe"].iloc[0]) == 10.0
    assert rows["ps"].iloc[0] is None or rows["ps"].isna().iloc[0]
    db.close()


def test_migration_is_idempotent(tmp_path):
    path = tmp_path / "twice.duckdb"
    Database(path).close()
    db = Database(path)  # 第二次打开会再跑一遍 ALTER，不能报错
    cols = db.query("PRAGMA table_info('index_valuation_weekly')")["name"].tolist()
    assert cols.count("ps") == 1
    db.close()
