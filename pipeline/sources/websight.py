"""WebSight v0.1 (HuggingFaceM4/WebSight, CC BY 4.0) 표본 받기.

WebSight는 언어 모델이 만든 웹 페이지 HTML과 그 스크린숏 82만 쌍이다. v0.1은 HTML 안에 CSS가 들어 있고
실제 사진이나 외부 자원을 쓰지 않는다. 저작자 표기(CC BY 4.0)만 지키면 저장, 표시, 분석이 모두 된다.

전체 파일(조각마다 약 440MB)을 받지 않는다. parquet는 열 단위로 저장되므로 HTTP 범위 요청으로
꼬리 정보와 고른 행 묶음의 text 열만 읽는다(묶음 하나에 약 50KB). 스크린숏 열은 받지 않고,
HTML을 우리 쪽 Chromium에서 네트워크를 막은 채 1280×800으로 다시 그린다(pipeline.ui_lane).

같은 씨앗이면 같은 행이 뽑힌다. 받은 행은 data/raw/websight/rows_<리비전>.jsonl에 저장해 다시 쓰고,
--offline이면 저장본만 쓴다.
"""

from __future__ import annotations

import io
import json
import random
from pathlib import Path
from typing import Any

import httpx

from pipeline.http import USER_AGENT, OfflineMiss, PoliteClient

SOURCE = "websight"
REPO = "HuggingFaceM4/WebSight"
API = f"https://huggingface.co/api/datasets/{REPO}"
ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw" / "websight"


class RangeFile(io.RawIOBase):
    """HTTP 범위 요청으로 읽는 파일. pyarrow.parquet가 필요한 부분만 읽게 한다."""

    def __init__(self, url: str, http: httpx.Client) -> None:
        self._http = http
        r = http.head(url, follow_redirects=True)
        r.raise_for_status()
        self.url = str(r.url)  # 서명된 CDN 주소. 한 번 풀어 두고 다시 쓴다
        self.size = int(r.headers["content-length"])
        self.pos = 0
        self.fetched = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = 0) -> int:
        base = {0: 0, 1: self.pos, 2: self.size}[whence]
        self.pos = base + offset
        return self.pos

    def readinto(self, b: Any) -> int:
        n = min(len(b), self.size - self.pos)
        if n <= 0:
            return 0
        r = self._http.get(self.url, headers={"Range": f"bytes={self.pos}-{self.pos + n - 1}"})
        r.raise_for_status()
        data = r.content
        b[: len(data)] = data
        self.pos += len(data)
        self.fetched += len(data)
        return len(data)


def dataset_info(client: PoliteClient) -> dict[str, Any]:
    return client.get_json(SOURCE, API).data


def shard_files(client: PoliteClient, revision: str, config_dir: str) -> list[dict[str, Any]]:
    got = client.get_json(SOURCE, f"{API}/tree/{revision}/{config_dir}").data
    return sorted((f for f in got if f["path"].endswith(".parquet")), key=lambda f: f["path"])


def resolve_url(revision: str, path: str) -> str:
    return f"https://huggingface.co/datasets/{REPO}/resolve/{revision}/{path}"


def sample_rows(
    client: PoliteClient,
    spec: dict[str, Any],
    *,
    seed: int,
    raw_dir: Path = RAW,
) -> list[dict[str, Any]]:
    """씨앗으로 조각 n개, 조각마다 행 묶음 하나, 묶음에서 행 k개를 골라 HTML을 돌려준다.

    행마다 {id, shard, row, html, file, revision}. 행 번호(row)는 조각 안의 순번이다.
    """
    revision = spec["revision"]
    cache = raw_dir / f"rows_{revision[:12]}_{seed}_{spec['shards']}x{spec['rows_per_shard']}.jsonl"
    if cache.exists():
        return [json.loads(x) for x in cache.read_text(encoding="utf-8").splitlines() if x.strip()]
    if client.offline:
        raise OfflineMiss(f"WebSight 저장본이 없습니다: {cache}")
    import pyarrow.parquet as pq

    files = shard_files(client, revision, spec["config_dir"])
    rnd = random.Random(seed)
    picks = sorted(rnd.sample(range(len(files)), int(spec["shards"])))
    rows: list[dict[str, Any]] = []
    with httpx.Client(timeout=120, headers={"User-Agent": USER_AGENT}) as http:
        for si in picks:
            f = files[si]
            rf = RangeFile(resolve_url(revision, f["path"]), http)
            pf = pq.ParquetFile(io.BufferedReader(rf, buffer_size=256 * 1024))
            md = pf.metadata
            rg = rnd.randrange(md.num_row_groups)
            start = sum(md.row_group(i).num_rows for i in range(rg))
            texts = pf.read_row_group(rg, columns=["text"]).column("text").to_pylist()
            for j in sorted(rnd.sample(range(len(texts)), min(int(spec["rows_per_shard"]), len(texts)))):
                row = start + j
                rows.append(
                    {
                        "id": f"{SOURCE}:{spec['config']}-{si:02d}-{row:05d}",
                        "shard": si,
                        "row": row,
                        "file": f["path"],
                        "revision": revision,
                        "html": texts[j],
                    }
                )
            print(f"  WebSight 조각 {si} 묶음 {rg}: {rf.fetched // 1024}KB", flush=True)
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    tmp.replace(cache)
    return rows


def card_license(info: dict[str, Any]) -> str:
    lic = (info.get("cardData") or {}).get("license")
    if isinstance(lic, list):
        lic = lic[0] if lic else ""
    return str(lic or "")


def check_rights(client: PoliteClient, row: dict[str, Any]) -> tuple[bool, str]:
    """데이터셋 카드의 라이선스가 아직 cc-by-4.0인지 새로 묻는다."""
    got = client.get_json(SOURCE, API, use_cache=False).data
    lic = card_license(got)
    if lic != "cc-by-4.0":
        return False, f"데이터셋 라이선스가 바뀜: {lic}"
    return True, "CC BY 4.0"
