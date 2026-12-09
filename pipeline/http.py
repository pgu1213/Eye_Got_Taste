"""수집용 HTTP 클라이언트 (구현 명세 W2의 요청 규칙).

- 호스트마다 초당 1회 이하로 요청한다.
- 식별용 헤더에는 프로젝트 이름만 적는다. 개인 이메일은 넣지 않는다.
- 응답을 data/raw/에 저장해 두고, 같은 요청은 다시 보내지 않는다.
  그래서 수집을 다시 실행하면 내려받기 없이 같은 장부가 나온다.
- offline=True이면 저장된 응답만 쓰고, 없으면 OfflineMiss를 낸다.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
USER_AGENT = "EyeGotTaste/0.1 (research prototype)"
# Wikimedia는 연락처가 있는 User-Agent에 훨씬 넉넉한 요청 제한을 준다. 연락처는 베르니가 허락한 값만
# 환경 변수 EGT_UA_CONTACT로 넣는다(코드와 저장소에는 적지 않는다).
_CONTACT = os.environ.get("EGT_UA_CONTACT", "").strip()
if _CONTACT:
    USER_AGENT = f"EyeGotTaste/0.2 ({_CONTACT}; research prototype) httpx/{httpx.__version__}"
MIN_INTERVAL = 1.0  # 초. 호스트마다
RETRIES = 4
RETRIES_429 = 10  # 요청 제한(429)은 Retry-After를 지키며 더 오래 기다린다
# 호스트별 간격. Commons API는 같은 출구 IP를 여러 사용자가 나눠 써서 1초 간격이면 429가 계속 난다(2026-12-09 실측)
HOST_INTERVAL = {"commons.wikimedia.org": 5.0, "thumb.wikimedia.org": 2.0, "upload.wikimedia.org": 2.0}
# 이 호스트들의 429는 '새 섬네일을 너무 많이 만든다'는 뜻이고 Retry-After가 600초라, 기다리지 않고 바로 실패로 돌려준다.
# 부르는 쪽(pipeline.modern)이 그 이미지를 '대기'로 남기고 다음 실행에서 다시 받는다. 캐시에 있는 섬네일은 그동안에도 받힌다.
HOST_NO_WAIT_429 = {"thumb.wikimedia.org", "upload.wikimedia.org"}


class OfflineMiss(RuntimeError):
    """offline 모드에서 저장된 응답이 없을 때."""


class HttpFailure(RuntimeError):
    def __init__(self, url: str, status: int | None, detail: str) -> None:
        super().__init__(f"{url}: {status} {detail}")
        self.url = url
        self.status = status


@dataclass(frozen=True)
class Cached:
    data: Any
    fetched_at: str
    url: str


def _now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


def request_key(method: str, url: str, params: dict[str, Any] | None, body: Any | None) -> str:
    blob = json.dumps(
        {"m": method.upper(), "u": url, "p": params or {}, "b": body}, sort_keys=True, ensure_ascii=False
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class PoliteClient:
    """호스트별 간격을 지키고 응답을 저장하는 클라이언트."""

    def __init__(
        self,
        raw_dir: Path = RAW_DIR,
        *,
        offline: bool = False,
        min_interval: float = MIN_INTERVAL,
        transport: httpx.BaseTransport | None = None,
        sleep: Any = time.sleep,
        timeout: float = 60.0,
    ) -> None:
        self.raw_dir = raw_dir
        self.offline = offline
        self.min_interval = min_interval
        self._sleep = sleep
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()
        headers = {"User-Agent": USER_AGENT, "AIC-User-Agent": USER_AGENT}
        self._http = httpx.Client(
            headers=headers, timeout=timeout, follow_redirects=True, transport=transport
        )
        self.requests_sent = 0

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> PoliteClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ---- 간격 -------------------------------------------------------------
    def _wait(self, host: str) -> None:
        with self._lock:
            last = self._last.get(host)
            now = time.monotonic()
            gap = max(self.min_interval, HOST_INTERVAL.get(host, 0.0)) if self.min_interval > 0 else 0.0
            if last is not None and now - last < gap:
                self._sleep(gap - (now - last))
            self._last[host] = time.monotonic()

    def _send(
        self,
        method: str,
        url: str,
        params: dict[str, Any] | None,
        body: Any | None,
        form: dict[str, str] | None = None,
    ) -> httpx.Response:
        host = urlsplit(url).netloc
        last_err: Exception | None = None
        attempt = 0
        limited = 0
        while attempt < RETRIES and limited < RETRIES_429:
            self._wait(host)
            try:
                self.requests_sent += 1
                if form is not None:  # SPARQL 끝점처럼 폼 인코딩 POST만 받는 곳
                    resp = self._http.request(
                        method, url, params=params, data=form, headers={"Accept": "application/sparql-results+json"}
                    )
                else:
                    resp = self._http.request(method, url, params=params, json=body)
            except httpx.TransportError as e:
                last_err = e
                print(f"  연결 오류 {host}: {str(e)[:80]}", file=sys.stderr, flush=True)
                self._sleep(2.0 * (2**attempt))
                attempt += 1
                continue
            if resp.status_code == 429 and host in HOST_NO_WAIT_429:
                raise HttpFailure(url, 429, f"Retry-After {resp.headers.get('Retry-After')}")
            if resp.status_code == 429:
                last_err = HttpFailure(url, 429, resp.text[:200])
                retry_after = resp.headers.get("Retry-After")
                wait = float(retry_after) + 1.0 if retry_after and retry_after.isdigit() else 10.0 * (limited + 1)
                print(f"  429 {host} {wait:.0f}초 대기", file=sys.stderr, flush=True)
                self._sleep(min(wait, 120.0))
                limited += 1
                continue
            if resp.status_code in (500, 502, 503, 504):
                last_err = HttpFailure(url, resp.status_code, resp.text[:200])
                retry_after = resp.headers.get("Retry-After")
                wait = float(retry_after) if retry_after and retry_after.isdigit() else 2.0 * (2**attempt)
                self._sleep(min(wait, 60.0))
                attempt += 1
                continue
            return resp
        raise HttpFailure(url, None, f"재시도 {attempt + limited}회 실패: {last_err}")

    # ---- JSON ------------------------------------------------------------
    def _json_path(self, namespace: str, key: str) -> Path:
        return self.raw_dir / namespace / key[:2] / f"{key}.json"

    def get_json(
        self,
        namespace: str,
        url: str,
        params: dict[str, Any] | None = None,
        *,
        method: str = "GET",
        body: Any | None = None,
        form: dict[str, str] | None = None,
        use_cache: bool = True,
    ) -> Cached:
        """JSON 응답을 돌려준다. use_cache=False이면 저장본을 무시하고 새로 묻는다(권리 재확인용).

        form을 주면 body 대신 폼 인코딩으로 보낸다.
        """
        key = request_key(method, url, params, body if form is None else {"form": form})
        path = self._json_path(namespace, key)
        if use_cache and path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            return Cached(data=saved["data"], fetched_at=saved["fetched_at"], url=saved["url"])
        if self.offline:
            raise OfflineMiss(f"저장된 응답이 없습니다: {method} {url} {params or ''}")
        resp = self._send(method, url, params, body, form)
        if resp.status_code >= 400:
            raise HttpFailure(url, resp.status_code, resp.text[:300])
        data = resp.json()
        fetched_at = _now()
        full_url = str(resp.request.url)
        if use_cache:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps({"url": full_url, "fetched_at": fetched_at, "data": data}, ensure_ascii=False),
                encoding="utf-8",
            )
            tmp.replace(path)
        return Cached(data=data, fetched_at=fetched_at, url=full_url)

    # ---- 파일 ------------------------------------------------------------
    def download(self, url: str, dest: Path) -> bool:
        """파일을 내려받는다. 이미 있으면 내려받지 않는다. 새로 받았으면 True."""
        if dest.exists() and dest.stat().st_size > 0:
            return False
        # 기관이 거절한 파일(4xx)은 그 응답도 저장해 두어, 다시 실행하거나 offline일 때 같은 실패가 나오게 한다
        failed = dest.with_name(dest.name + ".failed.json")
        if failed.exists():
            saved = json.loads(failed.read_text(encoding="utf-8"))
            raise HttpFailure(url, saved["status"], saved["detail"])
        if self.offline:
            raise OfflineMiss(f"저장된 파일이 없습니다: {url}")
        resp = self._send("GET", url, None, None)
        if resp.status_code >= 400:
            detail = resp.text[:200]
            if 400 <= resp.status_code < 500 and resp.status_code != 429:
                failed.parent.mkdir(parents=True, exist_ok=True)
                failed.write_text(
                    json.dumps({"status": resp.status_code, "detail": detail, "fetched_at": _now()}),
                    encoding="utf-8",
                )
            raise HttpFailure(url, resp.status_code, detail)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".tmp")
        tmp.write_bytes(resp.content)
        tmp.replace(dest)
        return True
