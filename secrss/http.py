"""Polite HTTP client with disk caching, retries and per-domain rate limits."""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import threading
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

log = logging.getLogger("secrss.http")

_BROWSERY_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0.0.0 Safari/537.36 secrss/1.0 (+https://github.com/security-papers-rss)"
)


@dataclass
class HttpResponse:
    url: str
    status: int
    text: str
    from_cache: bool = False

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300


class HttpClient:
    def __init__(self, settings, contact_email: str = "", logger=None):
        self.cache_dir = Path(settings.get("fetch.cache_dir", ".cache/http"))
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.timeout = float(settings.get("fetch.timeout_s", 30))
        self.min_interval = float(settings.get("fetch.politeness_delay_ms", 150)) / 1000.0
        self.cache_ttl_hours = float(settings.get("fetch.cache_ttl_hours", 12))
        self.contact_email = contact_email or ""
        ua = _BROWSERY_UA
        if self.contact_email and "@" in self.contact_email:
            ua += f" mailto:{self.contact_email}"
        self.session = requests.Session()
        retry = Retry(total=3, connect=3, read=3, backoff_factor=1.6,
                      status_forcelist=[429, 500, 502, 503, 504],
                      allowed_methods=["GET"], raise_on_status=False)
        adapter = HTTPAdapter(max_retries=retry, pool_maxsize=24)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)
        self.session.headers.update({
            "User-Agent": ua,
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        })
        self._domain_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
        self._domain_last: dict[str, float] = defaultdict(float)
        self._cache_lock = threading.Lock()

    # ---------- cache ----------
    def _cache_path(self, url: str, params: dict | None) -> Path:
        canon = url + ("?" + urlencode(sorted((params or {}).items())) if params else "")
        digest = hashlib.sha1(canon.encode("utf-8")).hexdigest()
        return self.cache_dir / f"{digest}.json.gz"

    def _cache_get(self, url: str, params: dict | None, ttl_hours: float):
        path = self._cache_path(url, params)
        if not path.exists():
            return None
        try:
            with gzip.open(path, "rt", encoding="utf-8") as fh:
                data = json.load(fh)
            age_h = (time.time() - data.get("ts", 0)) / 3600.0
            if age_h > ttl_hours:
                return None
            return HttpResponse(url=data.get("url", url), status=data.get("status", 0),
                                text=data.get("text", ""), from_cache=True)
        except Exception:
            return None

    def _cache_put(self, url: str, params: dict | None, resp: HttpResponse) -> None:
        path = self._cache_path(url, params)
        tmp = path.with_suffix(".tmp")
        try:
            with gzip.open(tmp, "wt", encoding="utf-8") as fh:
                json.dump({"url": resp.url, "status": resp.status, "text": resp.text[:30_000_000],
                           "ts": time.time()}, fh, ensure_ascii=False)
            with self._cache_lock:
                tmp.replace(path)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass

    # ---------- fetching ----------
    def _throttle(self, url: str) -> None:
        domain = urlsplit(url).netloc
        lock = self._domain_locks[domain]
        with lock:
            last = self._domain_last[domain]
            wait = last + self.min_interval - time.time()
            if wait > 0:
                time.sleep(wait)
            self._domain_last[domain] = time.time()

    def get(self, url: str, params: dict | None = None, ttl_hours: float | None = None,
            use_cache: bool = True) -> HttpResponse:
        ttl = self.cache_ttl_hours if ttl_hours is None else ttl_hours
        if use_cache:
            cached = self._cache_get(url, params, ttl)
            if cached is not None:
                return cached
        self._throttle(url)
        try:
            resp = self.session.get(url, params=params, timeout=self.timeout)
            text = resp.text if len(resp.content) <= 30_000_000 else ""
            out = HttpResponse(url=str(resp.url), status=resp.status_code, text=text)
        except requests.RequestException as exc:
            log.debug("GET failed %s: %s", url, exc)
            out = HttpResponse(url=url, status=0, text="")
        if out.status == 200 and use_cache:
            self._cache_put(url, params, out)
        return out

    def clear_cache(self) -> int:
        count = 0
        for path in self.cache_dir.glob("*.json.gz"):
            try:
                path.unlink()
                count += 1
            except Exception:
                pass
        return count


def fetch_many(jobs, http: HttpClient, workers: int = 8, logger=None):
    """Run (callable) jobs concurrently; each job does its own parsing.

    Jobs must be independent callables; HttpClient enforces per-domain
    politeness across threads.
    """
    results = []
    if not jobs:
        return results
    from concurrent.futures import ThreadPoolExecutor, as_completed

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(job): job for job in jobs}
        for fut in as_completed(futures):
            try:
                res = fut.result()
                if res is not None:
                    results.append(res)
            except Exception as exc:
                if logger:
                    logger.debug("job failed: %s", exc)
    return results
