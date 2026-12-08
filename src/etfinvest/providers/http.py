"""HTTP 小工具：统一 UA / Referer / 重试。"""
from __future__ import annotations

import json
import time
from typing import Any

import requests

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


class HttpError(RuntimeError):
    pass


class HttpClient:
    def __init__(self, timeout: float = 40.0, retries: int = 3):
        self.timeout = timeout
        self.retries = retries
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": UA,
                "Accept": "*/*",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Connection": "keep-alive",
            }
        )

    def get(self, url: str, *, headers: dict | None = None, params: dict | None = None) -> requests.Response:
        last_err: Exception | None = None
        for attempt in range(self.retries):
            try:
                r = self.session.get(
                    url,
                    headers=headers or {},
                    params=params,
                    timeout=self.timeout,
                )
                if r.status_code >= 500:
                    raise HttpError(f"HTTP {r.status_code} for {url}")
                if r.status_code >= 400:
                    raise HttpError(f"HTTP {r.status_code} for {url}")
                return r
            except Exception as e:  # noqa: BLE001
                last_err = e
                if attempt < self.retries - 1:
                    time.sleep(0.6 * (attempt + 1))
        raise HttpError(f"request failed: {url}: {last_err}")

    def get_json(self, url: str, **kw) -> Any:
        r = self.get(url, **kw)
        try:
            return r.json()
        except json.JSONDecodeError as e:  # noqa: PERF203
            raise HttpError(f"bad json from {url}: {r.text[:200]}") from e

    def get_bytes(self, url: str, **kw) -> bytes:
        return self.get(url, **kw).content
