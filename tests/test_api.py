"""API 冒烟测试（不依赖网络）。"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ETFINVEST_DATA", str(tmp_path))
    monkeypatch.setenv("ETFINVEST_DB", str(tmp_path / "api.duckdb"))
    monkeypatch.setenv("ETFINVEST_STATIC", str(tmp_path / "no-static"))
    import importlib

    from etfinvest import config as config_mod

    importlib.reload(config_mod)
    from etfinvest.api.app import create_app

    app = create_app(config_mod.Settings())
    db = app.state.ctx.db

    dates = pd.bdate_range("2021-01-01", periods=200)
    db.upsert(
        "index_daily",
        pd.DataFrame(
            {
                "code": "000300",
                "date": dates,
                "open": 100.0,
                "high": 101.0,
                "low": 99.0,
                "close": 100 + np.arange(200, dtype="float64"),
                "volume": 1e6,
                "amount": 1e9,
                "pe_ttm": 12 + np.arange(200) * 0.01,
                "cons_count": 300.0,
                "source": "test",
            }
        ),
        ["code", "date"],
    )
    db.upsert(
        "index_meta",
        pd.DataFrame(
            [
                {
                    "code": "000300",
                    "name": "沪深300",
                    "name_all": "沪深300指数",
                    "market": "SH",
                    "category": "宽基",
                    "danjuan_code": "SH000300",
                    "has_pe": True,
                    "has_pb": False,
                    "has_constituents": True,
                    "first_date": dates[0].date(),
                    "last_date": dates[-1].date(),
                    "note": None,
                    "updated_at": pd.Timestamp.now(),
                }
            ]
        ),
        ["code"],
    )
    db.upsert(
        "index_constituent",
        pd.DataFrame(
            [
                {
                    "code": "000300",
                    "as_of": pd.Timestamp("2022-01-31"),
                    "stock_code": "600519",
                    "stock_name": "贵州茅台",
                    "exchange": "上海证券交易所",
                    "weight": 5.0,
                }
            ]
        ),
        ["code", "as_of", "stock_code"],
    )
    with TestClient(app) as c:
        yield c


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["daily_rows"] == 200


def test_health_version_from_file(client, tmp_path, monkeypatch):
    monkeypatch.setenv("ETFINVEST_HOME", str(tmp_path))
    (tmp_path / "VERSION").write_text("0.1.0+20261210\n", encoding="utf-8")
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["version"] == "0.1.0+20261210"


def test_health_version_missing_returns_unknown(client, tmp_path, monkeypatch):
    monkeypatch.setenv("ETFINVEST_HOME", str(tmp_path))  # 空目录：没有 VERSION
    monkeypatch.delenv("GIT_COMMIT", raising=False)
    r = client.get("/api/health")
    assert r.status_code == 200  # 缺文件不得改变状态码
    body = r.json()
    assert body["version"] == "unknown"
    assert body["commit"] == "unknown"
    assert body["daily_rows"] == 200  # 原契约不受影响


def test_health_commit_from_env(client, tmp_path, monkeypatch):
    monkeypatch.setenv("ETFINVEST_HOME", str(tmp_path))
    monkeypatch.setenv("GIT_COMMIT", "d2022c7abc123")
    (tmp_path / "VERSION").write_text("0.1.0+20261210\n", encoding="utf-8")
    body = client.get("/api/health").json()
    assert body["commit"] == "d2022c7abc123"


def test_catalog(client):
    body = client.get("/api/catalog").json()
    assert "pe" in body["variables"]
    assert any(b["id"] == "pe_pb_avg" for b in body["builtin_indicators"])


def test_indices_list(client):
    items = client.get("/api/indices").json()["items"]
    assert items[0]["code"] == "000300"
    assert items[0]["last_close"] is not None


def test_series(client):
    r = client.get(
        "/api/indices/000300/series",
        params={"expressions": "pe,(pe+pb)/2", "window": "1y"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["dates"]) == 200
    assert body["indicators"][0]["values"][-1] is not None
    # PB 没数据 → 该指标整列为空，但接口不报错
    assert body["indicators"][1]["values"][-1] is None


def test_series_bad_window(client):
    r = client.get("/api/indices/000300/series", params={"window": "abc"})
    assert r.status_code == 400


def test_series_unknown_index(client):
    assert client.get("/api/indices/999999/series").status_code == 404


def test_snapshot_and_percentile(client):
    body = client.get(
        "/api/indices/000300/snapshot",
        params={"expressions": "pe", "as_of": "2021-06-01", "window": "1y"},
    ).json()
    item = body["indicators"][0]
    assert item["ok"] and item["date"] == "2021-06-01"

    p = client.get(
        "/api/indices/000300/percentile",
        params={"expression": "pe", "as_of": "2021-06-01", "window": "1y"},
    ).json()
    assert p["ok"] and 0 <= p["percentile"] <= 1

    bad = client.get(
        "/api/indices/000300/percentile", params={"expression": "pe + nope"}
    )
    assert bad.status_code == 400


def test_constituents(client):
    body = client.get("/api/indices/000300/constituents").json()
    assert body["count"] == 1
    assert body["items"][0]["weight"] == 5.0


def test_custom_indicator_roundtrip(client):
    ok = client.post(
        "/api/indicators",
        json={"name": "我的指标", "expression": "(pe + pb) / 2"},
    )
    assert ok.status_code == 200, ok.text
    listed = client.get("/api/indicators").json()
    assert any(i["name"] == "我的指标" for i in listed["custom"])

    bad = client.post(
        "/api/indicators", json={"name": "坏", "expression": "__import__('os')"}
    )
    assert bad.status_code == 400


def test_sync_runs(client):
    assert client.get("/api/sync/runs").status_code == 200
    assert client.get("/api/macro/bond-yield").json() == {"dates": [], "values": []}


# --------------------------------------------------------------- 静态页安全
@pytest.fixture()
def static_client(tmp_path):
    """带真实静态目录的 app：验证 SPA 兜底路由不会越出 dist。"""
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>spa</html>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("TOP-SECRET", encoding="utf-8")

    monkeypatch_env = {
        "ETFINVEST_DATA": str(tmp_path / "data"),
        "ETFINVEST_DB": str(tmp_path / "data" / "s.duckdb"),
        "ETFINVEST_STATIC": str(dist),
    }
    import os

    old = {k: os.environ.get(k) for k in monkeypatch_env}
    os.environ.update(monkeypatch_env)
    try:
        import importlib

        from etfinvest import config as config_mod

        importlib.reload(config_mod)
        from etfinvest.api.app import create_app

        app = create_app(config_mod.Settings())
        with TestClient(app) as c:
            yield c
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        importlib.reload(config_mod)


def test_spa_serves_deep_link(static_client):
    r = static_client.get("/indices/000300")
    assert r.status_code == 200
    assert "spa" in r.text


def test_spa_serves_assets(static_client):
    r = static_client.get("/assets/app.js")
    assert r.status_code == 200
    assert "console.log" in r.text


@pytest.mark.parametrize(
    "path",
    [
        "/..%2f..%2fsecret.txt",
        "/..%2fsecret.txt",
        "/%2e%2e%2fsecret.txt",
        "/C:%5CWindows%5Cwin.ini",
    ],
)
def test_spa_blocks_path_traversal(static_client, path):
    r = static_client.get(path)
    assert r.status_code == 404, r.text
    assert "TOP-SECRET" not in r.text


def test_cors_only_allows_loopback(static_client):
    evil = static_client.get("/api/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in {k.lower() for k in evil.headers}
    good = static_client.get("/api/health", headers={"Origin": "http://127.0.0.1:8848"})
    assert good.headers.get("access-control-allow-origin") == "http://127.0.0.1:8848"


# --------------------------------------------------------------- 首屏 overview
def test_overview_endpoint(client):
    r = client.get("/api/indices/000300/overview", params={"metric": "pe", "window": "1y"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["metric"] == "pe"
    assert body["value"] is not None
    assert body["percentiles"]["window"]["ok"] is True
    assert set(body["zones"]) == {"p20", "p40", "p50", "p60", "p80"}
    assert set(body["verdicts"]) == {"volume", "valuation", "roe"}


def test_overview_rejects_unknown_metric(client):
    r = client.get("/api/indices/000300/overview", params={"metric": "magic"})
    assert r.status_code == 400


def test_overview_rejects_bad_window(client):
    r = client.get("/api/indices/000300/overview", params={"metric": "pe", "window": "zzz"})
    assert r.status_code == 400


def test_overview_unknown_index(client):
    assert client.get("/api/indices/999999/overview").status_code == 404


def test_overview_missing_metric_is_200_with_reason(client):
    r = client.get("/api/indices/000300/overview", params={"metric": "ps"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False and body["error"]


def test_series_bands_five(client):
    three = client.get("/api/indices/000300/series", params={"expressions": "pe", "window": "1y"}).json()
    five = client.get(
        "/api/indices/000300/series",
        params={"expressions": "pe", "window": "1y", "bands": "5"},
    ).json()
    off = client.get(
        "/api/indices/000300/series",
        params={"expressions": "pe", "window": "1y", "bands": "0"},
    ).json()
    assert "p30" in three["indicators"][0]
    assert "p20" in five["indicators"][0] and "p80" in five["indicators"][0]
    assert "p50" not in off["indicators"][0]


def test_meta_has_valuation_anchor(client):
    body = client.get("/api/indices/000300").json()
    assert "valuation_last_date" in body
    assert "valuation_stale_days" in body
    assert "has_ps" in body
    assert body["coverage"]["close"] == 1.0
