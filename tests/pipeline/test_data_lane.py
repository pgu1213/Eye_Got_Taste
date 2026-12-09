"""데이터 갈래(W2~W4) 경로를 네트워크 없이 끝까지 돌려 보는 검사.

가짜 미술관 → 수집과 장부 → 다시 실행(내려받기 없음) → 권리 재확인 → 양식 개념 → 계측과 가짜 임베딩
→ release_inputs → build_release → 릴리스 일곱 조건(재현 포함).
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from pipeline import collect as collect_mod
from pipeline import release_inputs
from pipeline.dedup import century, creator_key, hamming, phash, violations
from pipeline.embed import ImageModel, embed_cache_path
from pipeline.embed import run as embed_run
from pipeline.http import OfflineMiss, PoliteClient
from pipeline.kb import KB_DIR, lint, load_kb
from pipeline.ledger import read_jsonl, verify_rights
from pipeline.styles import load_styles, style_relations
from pipeline.styles import run as styles_run
from tests.pipeline.fake_sources import FakeWorld

ROOT = Path(__file__).resolve().parents[2]


def _client(world: FakeWorld, raw: Path, offline: bool = False) -> PoliteClient:
    return PoliteClient(
        raw, offline=offline, transport=world.transport(), sleep=lambda s: None, min_interval=0
    )


# ---- 작은 단위 ----------------------------------------------------------------
def test_phash_and_hamming() -> None:
    rng = np.random.default_rng(0)
    a = Image.fromarray((rng.random((200, 300, 3)) * 255).astype("uint8"))
    b = a.resize((150, 100))
    c = Image.fromarray((rng.random((200, 300, 3)) * 255).astype("uint8"))
    assert hamming(phash(a), phash(a)) == 0
    assert hamming(phash(a), phash(b)) <= 6
    assert hamming(phash(a), phash(c)) > 6


def test_century_and_creator() -> None:
    assert century(1884, 1886) == "19"
    assert century(1900, 1900) == "19"
    assert century(1901, None) == "20"
    assert century(-500, -450) == "-5"
    assert century(None, None) == "unknown"
    assert creator_key("Unknown") is None
    assert creator_key("Anonymous artist") is None
    assert creator_key("Claude Monet") == "claude monet"


def _cand(i: int, stratum: str, creator: str = "", year: int = 1850, ph: str | None = None) -> dict[str, Any]:
    return {
        "id": f"x:{i:03d}",
        "stratum": stratum,
        "creator": creator,
        "date_start": year,
        "date_end": year,
        "image": {"sha256": f"{i:064x}", "phash": ph or f"{(i * 0x9E3779B97F4A7C15) % 2**64:016x}"},
    }


def test_selector_caps_and_duplicates() -> None:
    from pipeline.dedup import Selector

    sel = Selector(target=10)  # 갈래 2장, 작가 5장, 세기 3장
    strata = ["painting", "print", "drawing", "textile", "design"]
    pool = [_cand(i, strata[i % 5], year=1500 + 100 * (i % 4)) for i in range(40)]
    pool.insert(3, _cand(999, "photograph", ph=pool[0]["image"]["phash"]))  # pHash가 같은 사진
    for c in pool:
        if sel.full:
            break
        if sel.blocked_by_caps(c):
            continue
        if sel.duplicate_of(c):
            sel.sel.duplicates.append((c["id"], "", 0))
            continue
        sel.accept(c)
    res = sel.finish()
    assert len(res.accepted) == 10
    assert [d[0] for d in res.duplicates] == ["x:999"]
    assert violations(res.accepted)["ok"]

    # 목표보다 적게 모이면 실제 수 기준 상한으로 다시 자른다
    few = Selector(target=100)
    for c in [_cand(i, "painting" if i < 6 else "print", creator="Same Hand") for i in range(8)]:
        if not few.blocked_by_caps(c):
            few.accept(c)
    out = few.finish()
    assert violations(out.accepted)["ok"]
    assert out.trimmed


def test_candidates_recheck_rights() -> None:
    from pipeline.sources import aic, cleveland

    assert aic.to_candidate({"id": 1, "is_public_domain": False, "image_id": "a"}, "painting", "t") is None
    assert aic.to_candidate({"id": 1, "is_public_domain": True, "image_id": None}, "painting", "t") is None
    rec = {"id": 2, "share_license_status": "Copyrighted", "images": {"web": {"url": "u"}}}
    assert cleveland.to_candidate(rec, "painting", "t") is None
    rec["share_license_status"] = "CC0"
    c = cleveland.to_candidate(rec, "painting", "t")
    assert c is not None and c["license"] == "CC0" and c["id"] == "cleveland:2"


# ---- 수집에서 릴리스까지 --------------------------------------------------------
class FakeModel(ImageModel):
    """이미지 통계에서 만든 결정적 벡터. 문장은 해시로 만든 벡터."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.model_id = {"csd": "tomg-group-umd/CSD-ViT-L", "siglip2": "google/siglip2-base-patch16-224"}.get(
            name, "openai/clip-vit-base-patch16"
        )
        self.info = {"name": self.model_id, "revision": "fake", "weights_sha256": "0" * 64}
        self.dim = {"csd": 96, "siglip2": 64, "clip": 64}[name]
        self.proj = np.random.default_rng(len(name)).normal(size=(3 * 16 * 16 + 3, self.dim))

    def images(self, batch: Any) -> Any:
        out = []
        for im in batch:
            a = np.asarray(im.convert("RGB").resize((16, 16)), dtype=np.float64) / 255.0
            f = np.concatenate([a.flatten(), a.mean(axis=(0, 1))])
            out.append(np.tanh(f @ self.proj / 8.0))
        return np.array(out, dtype=np.float32)

    def texts(self, sentences: Any) -> Any:
        vs = []
        for s in sentences:
            seed = int(hashlib.sha256(f"{self.name}:{s}".encode()).hexdigest()[:8], 16)
            vs.append(np.random.default_rng(seed).normal(size=self.dim))
        return np.array(vs, dtype=np.float32)


@pytest.fixture(scope="module")
def lane(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp = tmp_path_factory.mktemp("lane")
    raw, images, manifests, cache = tmp / "raw", tmp / "images", tmp / "manifests", tmp / "cache"
    kb_dir = tmp / "kb"
    shutil.copytree(KB_DIR, kb_dir)
    world = FakeWorld(per_type=12)

    with _client(world, raw) as client:
        collect_mod.probe_source_types(client, manifests / "source_types.json")
        report = collect_mod.collect(
            client,
            80,
            pages=2,
            types_file=manifests / "source_types.json",
            images_dir=images,
            manifests=manifests,
            excluded={"aic:1005"},
        )
    first_requests = len(world.requests)
    ledger_1 = (manifests / "ledger.jsonl").read_bytes()
    collection_1 = (manifests / "collection.jsonl").read_bytes()

    with _client(world, raw, offline=True) as client:
        report_2 = collect_mod.collect(
            client,
            80,
            pages=2,
            types_file=manifests / "source_types.json",
            images_dir=images,
            manifests=manifests,
            excluded={"aic:1005"},
        )
    return {
        "tmp": tmp,
        "world": world,
        "raw": raw,
        "images": images,
        "manifests": manifests,
        "cache": cache,
        "kb_dir": kb_dir,
        "report": report,
        "report_2": report_2,
        "first_requests": first_requests,
        "ledger_1": ledger_1,
        "collection_1": collection_1,
    }


def test_collect_rules(lane: dict[str, Any]) -> None:
    rep = lane["report"]
    refs = read_jsonl(lane["manifests"] / "collection.jsonl")
    ledger = read_jsonl(lane["manifests"] / "ledger.jsonl")
    assert rep["accepted"] == len(refs) == len(ledger) > 40
    assert {r["license"] for r in ledger} == {"CC0"}
    assert all(r["storable"] and r["displayable"] and r["ai_analyzable"] for r in ledger)
    ids = {r["id"] for r in refs}
    assert "aic:1005" not in ids  # 제외 목록
    assert not any("nude" in r["title"].casefold() for r in refs)
    assert rep["filtered"].get("short_side_lt_600", 0) > 0
    assert rep["filtered"].get("nude_subject", 0) > 0
    # 클리블랜드가 섞어 보낸 저작권 레코드(유형마다 넷째)는 후보 단계에서 빠진다
    assert "cleveland:5004" not in ids
    # 같은 그림이 두 번 들어오지 않는다
    assert rep["checks"]["ok"] and rep["checks"]["duplicate_pairs"] == 0
    assert violations(refs)["ok"]
    assert len({r["image"]["sha256"] for r in refs}) == len(refs)
    # 장부의 sha256은 실제 파일과 같다
    for r in ledger[:10]:
        p = collect_mod.image_path(r["id"], lane["images"])
        assert hashlib.sha256(p.read_bytes()).hexdigest() == r["sha256"]


def test_collect_is_reproducible_offline(lane: dict[str, Any]) -> None:
    assert lane["report_2"]["requests_sent"] == 0
    assert lane["report_2"]["downloaded_now"] == 0
    assert (lane["manifests"] / "ledger.jsonl").read_bytes() == lane["ledger_1"]
    assert (lane["manifests"] / "collection.jsonl").read_bytes() == lane["collection_1"]


def test_offline_miss_raises(tmp_path: Path) -> None:
    with PoliteClient(tmp_path, offline=True) as c, pytest.raises(OfflineMiss):
        c.get_json("x", "https://api.artic.edu/api/v1/artworks/1")


def test_strata_validation_rejects_unknown_type(lane: dict[str, Any]) -> None:
    types = json.loads((lane["manifests"] / "source_types.json").read_text())
    strata = collect_mod.load_strata()
    strata["strata"]["painting"]["aic"] = [{"artwork_type_title": ["Paintings (guessed)"]}]
    errs = collect_mod.validate_strata(strata, types)
    assert any("Paintings (guessed)" in e for e in errs)
    assert not collect_mod.validate_strata(collect_mod.load_strata(), types)


def test_verify_rights(lane: dict[str, Any]) -> None:
    rows = read_jsonl(lane["manifests"] / "ledger.jsonl")
    world: FakeWorld = lane["world"]
    with _client(world, lane["tmp"] / "raw_verify") as client:
        ok = verify_rights(client, rows, sample=10)
    assert ok["passed"] == ok["sample"] == 10
    world.revoked = {r["id"] for r in rows}
    with _client(world, lane["tmp"] / "raw_verify") as client:
        bad = verify_rights(client, rows, sample=10)
    world.revoked = set()
    assert bad["passed"] == 0


def test_styles_and_release(lane: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    refs = read_jsonl(lane["manifests"] / "collection.jsonl")
    styles_dir = lane["kb_dir"] / "concepts" / "styles"
    with _client(lane["world"], lane["raw"]) as client:
        rep = styles_run(client, refs, styles_dir, min_refs=3)
    styles = {s["term"]: s for s in load_styles(styles_dir)}
    assert styles["Impressionism"]["status"] == "reviewed"
    assert styles["Impressionism"]["aat_id"] == "300021503"
    assert styles["Impressionism"]["label"]["ko"] == "인상주의"
    assert styles["Ukiyo-e"]["status"] == "held" and styles["Ukiyo-e"]["held_reason"] == "aat_ambiguous"
    assert styles["Edo period (1615-1868)"]["held_reason"] == "aat_no_match"
    assert styles["Art Deco"]["status"] == "reviewed"
    aat_src = next(x for x in styles["Art Deco"]["sources"] if x["type"] == "aat")
    assert aat_src["match"] == "exact_label_without_qualifier"  # 'Art Deco (style)'에서 한정어를 떼고 맞춤
    assert rep["reviewed"] == sum(1 for v in styles.values() if v["status"] == "reviewed") >= 2
    rels = style_relations(list(styles.values()))
    assert {"type": "INFLUENCED_BY", "from": "style.art_deco", "to": "style.impressionism"} in [
        {k: r[k] for k in ("type", "from", "to")} for r in rels
    ]
    assert lint(load_kb(lane["kb_dir"])) == []

    # 계측과 가짜 임베딩
    paths = [collect_mod.image_path(r["id"], lane["images"]) for r in refs]
    erep = embed_run(
        refs,
        paths,
        ["csd", "siglip2", "clip"],
        kb=load_kb(lane["kb_dir"]),
        cache=lane["cache"],
        loader=FakeModel,
        models_file=lane["manifests"] / "models.json",
        log=lambda s: None,
    )
    assert erep["csd"]["computed"] == len(refs)
    assert erep["csd"]["flip_check"]["ok"]
    assert embed_cache_path("clip", refs[0]["image"]["sha256"], lane["cache"]).exists()
    again = embed_run(
        refs,
        paths,
        ["siglip2"],
        kb=load_kb(lane["kb_dir"]),
        cache=lane["cache"],
        loader=FakeModel,
        models_file=lane["manifests"] / "models.json",
        log=lambda s: None,
    )
    assert again["siglip2"]["computed"] == 0  # 캐시

    # release_inputs → 릴리스 → 일곱 조건(재현 포함)
    monkeypatch.setattr(release_inputs, "MANIFESTS", lane["manifests"])
    monkeypatch.setattr(release_inputs, "IMAGES_DIR", lane["images"])
    monkeypatch.setattr(release_inputs, "CACHE", lane["cache"])
    monkeypatch.setattr(release_inputs, "KB_DIR", lane["kb_dir"])
    monkeypatch.setattr(release_inputs, "MODELS_FILE", lane["manifests"] / "models.json")
    from eval.checks.release import check_release
    from pipeline.release import build_release

    inputs = release_inputs.assemble({"version": "0.0.test", "style_space": "auto"})
    assert inputs.style_space_name == "csd+siglip2"
    assert inputs.build["args"]["style_space"] == "csd+siglip2"
    assert set(inputs.agreement) >= {"attr.form.ornament", "perception.calm_energetic"}
    assert not any(c["kind"] == "style" for c in inputs.kb.concepts)
    assert [m["name"] for m in inputs.models] == [
        "tomg-group-umd/CSD-ViT-L",
        "google/siglip2-base-patch16-224",
        "openai/clip-vit-base-patch16",
    ]
    out = lane["tmp"] / "release"
    m = build_release(inputs, out, run_check=False)
    assert m["style_space"] == "csd+siglip2"
    assert check_release(out, rebuild=True) == []
    concepts = {c["id"]: c for c in json.loads((out / "concepts.json").read_text())}
    assert concepts["style.impressionism"]["status"] == "reviewed"
    rel_ids = json.loads((out / "relations.json").read_text())
    assert any(r["type"] == "INFLUENCED_BY" for r in rel_ids)

    # CSD가 없으면 siglip2-only로 내려간다
    inputs2 = release_inputs.assemble({"version": "0.0.test", "style_space": "siglip2-only"})
    assert inputs2.style_space_name == "siglip2-only"
    assert len(inputs2.embedding_blocks) == 1


def test_rejected_download_replays_offline(tmp_path: Path) -> None:
    """기관이 거절한 이미지는 실패도 저장되어, 다시 실행하거나 offline일 때 같은 오류가 나온다."""
    import httpx

    from pipeline.http import HttpFailure, PoliteClient

    calls = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(403, text="Requests for scales in excess of 100% are not allowed.")

    dest = tmp_path / "img" / "a.jpg"
    errors = []
    for offline in (False, False, True):
        client = PoliteClient(
            tmp_path / "raw", offline=offline, transport=httpx.MockTransport(handler), sleep=lambda _s: None
        )
        with pytest.raises(HttpFailure) as e:
            client.download("https://example.org/a.jpg", dest)
        errors.append(str(e.value))
        client.close()
    assert calls["n"] == 1
    assert len(set(errors)) == 1 and "403" in errors[0]
