"""命令行入口。

    python -m etfinvest serve            # 起服务（API + 前端同端口）
    python -m etfinvest seed             # 首次同步内置指数清单
    python -m etfinvest sync 000300 ...  # 增量/全量同步指定指数
    python -m etfinvest macro --months 13
    python -m etfinvest add 931151
    python -m etfinvest status
"""
from __future__ import annotations

import argparse
import sys
import time

from .catalog import BUILTIN_INDICES, normalize_code
from .config import settings
from .service.series import SeriesService
from .service.sync import SyncService
from .store.db import Database


def _services():
    settings.ensure_dirs()
    try:
        db = Database(settings.db_path)
    except Exception as e:  # noqa: BLE001
        msg = str(e)
        if "正在使用" in msg or "already open" in msg.lower() or "lock" in msg.lower():
            print(
                "数据库被另一个进程占用（DuckDB 同一时刻只能有一个写进程）。",
                "→ 服务开着时，请用页面上的「同步本指数」按钮，或先停掉服务再跑 CLI。",
                f"   db: {settings.db_path}",
                file=sys.stderr,
                sep="\n",
            )
            raise SystemExit(3) from e
        raise
    series = SeriesService(db)
    sync = SyncService(db, settings, series=series)
    return db, series, sync


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    if settings.static_dir is None:
        print(
            "[warn] 没找到前端构建产物（web/dist）。后端会起，但页面只显示提示。\n"
            "       构建：cd web && npm install && npm run build",
            file=sys.stderr,
        )
    print(f"API + 页面: http://{args.host}:{args.port}")
    print(f"数据库    : {settings.db_path}")
    uvicorn.run(
        "etfinvest.api.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level=args.log_level,
    )
    return 0


def cmd_seed(args: argparse.Namespace) -> int:
    db, series, sync = _services()
    codes = args.codes or [c for c, _, _ in BUILTIN_INDICES]
    print(f"开始同步 {len(codes)} 个指数 -> {settings.db_path}")
    ok = partial = 0
    t0 = time.time()
    for i, code in enumerate(codes, 1):
        res = sync.sync_index(
            code, with_weights=not args.no_weights, with_valuation=not args.no_valuation
        )
        flag = {"ok": "OK  ", "partial": "PART", "error": "FAIL"}[res["status"]]
        print(f"[{i:>3}/{len(codes)}] {flag} {code} rows={res['rows']} | {'; '.join(res['messages'])[:150]}")
        if res["status"] == "ok":
            ok += 1
        elif res["status"] == "partial":
            partial += 1
    print(f"完成：ok={ok} partial={partial} error={len(codes) - ok - partial} 用时 {time.time() - t0:.1f}s")
    return 0 if ok else 1


def cmd_sync(args: argparse.Namespace) -> int:
    db, series, sync = _services()
    if not args.codes:
        print("请给出指数代码，或使用 seed 同步全量内置清单", file=sys.stderr)
        return 2
    for code in args.codes:
        res = sync.sync_index(
            normalize_code(code),
            with_weights=not args.no_weights,
            with_valuation=not args.no_valuation,
        )
        print(f"{res['code']}: {res['status']} rows={res['rows']} | {'; '.join(res['messages'])}")
    return 0


def cmd_macro(args: argparse.Namespace) -> int:
    db, series, sync = _services()
    if args.csv:
        res = sync.import_macro_csv(args.csv)
        print(f"国债收益率(CSV): {res['status']} rows={res['rows']} | {res['message']}")
        return 0 if res["status"] == "ok" else 1
    res = sync.sync_macro(months=args.months)
    print(f"国债收益率: {res['status']} rows={res['rows']} | {res['message']}")
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    db, series, sync = _services()
    for code in args.codes:
        res = sync.sync_index(normalize_code(code))
        print(f"{res['code']}: {res['status']} rows={res['rows']} | {'; '.join(res['messages'])}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    db, series, sync = _services()
    rows = db.query(
        """
        SELECT m.code, m.name, m.category,
               (SELECT count(*) FROM index_daily d WHERE d.code = m.code) AS daily_rows,
               (SELECT count(*) FROM index_valuation_weekly v WHERE v.code = m.code) AS weekly_rows,
               (SELECT count(*) FROM index_constituent c WHERE c.code = m.code) AS cons_rows,
               m.first_date, m.last_date
        FROM index_meta m ORDER BY m.category, m.code
        """
    )
    if len(rows) == 0:
        print("库是空的。先跑 python -m etfinvest seed")
        return 0
    for r in rows.itertuples():
        print(
            f"{r.code:<8} {str(r.name)[:14]:<16} {str(r.category):<6} "
            f"daily={r.daily_rows:<6} weekly={r.weekly_rows:<5} cons={r.cons_rows:<5} "
            f"{r.first_date} ~ {r.last_date}"
        )
    macro = db.query("SELECT count(*) AS n, min(date) AS f, max(date) AS l FROM macro_daily")
    if len(macro):
        print(f"\nmacro_daily: {macro['n'].iloc[0]} 行 ({macro['f'].iloc[0]} ~ {macro['l'].iloc[0]})")
    runs = db.query("SELECT count(*) AS n FROM sync_run")
    print(f"sync_run: {runs['n'].iloc[0]} 条日志")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="etfinvest", description="指数/ETF 估值分析")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="启动服务")
    s.add_argument("--host", default=settings.host)
    s.add_argument("--port", type=int, default=settings.port)
    s.add_argument("--reload", action="store_true")
    s.add_argument("--log-level", default="info")
    s.set_defaults(func=cmd_serve)

    s = sub.add_parser("seed", help="同步内置指数清单（首次用）")
    s.add_argument("codes", nargs="*", help="只同步指定代码")
    s.add_argument("--no-weights", action="store_true")
    s.add_argument("--no-valuation", action="store_true")
    s.set_defaults(func=cmd_seed)

    s = sub.add_parser("sync", help="同步指定指数")
    s.add_argument("codes", nargs="*")
    s.add_argument("--no-weights", action="store_true")
    s.add_argument("--no-valuation", action="store_true")
    s.set_defaults(func=cmd_sync)

    s = sub.add_parser("add", help="新增/刷新单个指数")
    s.add_argument("codes", nargs="+")
    s.set_defaults(func=cmd_add)

    s = sub.add_parser("macro", help="同步 10Y 国债收益率")
    s.add_argument("--months", type=int, default=13)
    s.add_argument("--csv", help="改用本地 CSV 导入（date,value），源站限流时的逃生通道")
    s.set_defaults(func=cmd_macro)

    s = sub.add_parser("status", help="看看库里有什么")
    s.set_defaults(func=cmd_status)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
