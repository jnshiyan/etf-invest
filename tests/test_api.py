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
