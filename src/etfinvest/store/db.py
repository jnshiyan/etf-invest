"""DuckDB 存储层：一个文件就是全部状态。"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Iterable, Sequence

import duckdb
import pandas as pd

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

# 老库升级：CREATE TABLE IF NOT EXISTS 不会补列，这里逐条 ALTER（幂等）
MIGRATIONS = [
    "ALTER TABLE index_valuation_weekly ADD COLUMN IF NOT EXISTS ps DOUBLE",
    "ALTER TABLE index_valuation_weekly ADD COLUMN IF NOT EXISTS source_detail VARCHAR",
]


class Database:
    """极薄的 DuckDB 封装。

    - 一个文件（data/market.duckdb），备份=复制
    - 连接按线程缓存（duckdb 连接不可跨线程共享）
    - 写操作串行化（DuckDB 单写者）
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._write_lock = threading.Lock()
        self.init_schema()

    # ---------------------------------------------------------------- conn
    @property
    def conn(self) -> duckdb.DuckDBPyConnection:
        c = getattr(self._local, "conn", None)
        if c is None:
            c = duckdb.connect(str(self.path))
            self._local.conn = c
        return c

    def init_schema(self) -> None:
        sql = SCHEMA_PATH.read_text(encoding="utf-8")
        with self._write_lock:
            self.conn.execute(sql)
            for stmt in MIGRATIONS:
                try:
                    self.conn.execute(stmt)
                except duckdb.Error:
                    # 极老的库或已迁移过的情形：忽略即可，后续查询会暴露真正的问题
                    pass

    def close(self) -> None:
        c = getattr(self._local, "conn", None)
        if c is not None:
            c.close()
            self._local.conn = None

    # ---------------------------------------------------------------- read
    def query(self, sql: str, params: Sequence | None = None) -> pd.DataFrame:
        return self.conn.execute(sql, params or []).fetch_df()

    # ---------------------------------------------------------------- write
    def upsert(self, table: str, df: pd.DataFrame, pk: Iterable[str]) -> int:
        """按主键覆盖写入。df 的列必须是表的子集。"""
        if df is None or len(df) == 0:
            return 0
        pk = list(pk)
        cols = list(df.columns)
        tmp = f"_tmp_{table}"
        with self._write_lock:
            conn = self.conn
            conn.register(tmp, df)
            try:
                cond = " AND ".join(f't."{c}" = {tmp}."{c}"' for c in pk)
                conn.execute(f'DELETE FROM {table} t USING {tmp} WHERE {cond}')
                collist = ", ".join(f'"{c}"' for c in cols)
                conn.execute(
                    f'INSERT INTO {table} ({collist}) SELECT {collist} FROM {tmp}'
                )
            finally:
                conn.unregister(tmp)
        return len(df)

    def log_sync(
        self,
        run_id: str,
        kind: str,
        target: str,
        status: str,
        rows: int = 0,
        message: str = "",
        started_at=None,
        finished_at=None,
    ) -> None:
        import datetime as _dt

        now = _dt.datetime.now()
        df = pd.DataFrame(
            [
                {
                    "id": run_id,
                    "kind": kind,
                    "target": target,
                    "started_at": started_at or now,
                    "finished_at": finished_at or now,
                    "rows": int(rows),
                    "status": status,
                    "message": (message or "")[:2000],
                }
            ]
        )
        self.upsert("sync_run", df, ["id"])
