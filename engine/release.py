"""지식 베이스 릴리스 읽기 전용 로더 (구현 명세 4장).

릴리스 폴더는 한 번 만들면 바뀌지 않는다. 이 모듈은 파일을 읽기만 하고,
시작할 때 manifest.json의 해시와 실제 파일을 대조한다.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from engine.types import (
    AttributeInfo,
    Chip,
    Concept,
    Pair,
    Reference,
    Relation,
    Rights,
    Text,
)

RELEASE_FILES: tuple[str, ...] = (
    "concepts.json",
    "relations.json",
    "references.jsonl",
    "attributes.npy",
    "attribute_tiers.json",
    "style.npy",
    "sim.npy",
    "attr_directions.npy",
    "palettes.npy",
    "pairs.json",
    "chips.json",
    "seeds.json",
    "applications.web.json",
)


class ReleaseError(RuntimeError):
    pass


def image_key(reference_id: str) -> str:
    """참조 식별자를 파일 이름으로. 윈도에서도 쓸 수 있게 콜론을 밑줄로 바꾼다."""
    return reference_id.replace(":", "_").replace("/", "_")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _concept_from_dict(d: dict[str, Any]) -> Concept:
    poles = {k: Text.from_dict(v) for k, v in (d.get("poles") or {}).items()} or None
    chips = {k: Text.from_dict(v) for k, v in (d.get("chips") or {}).items()} or None
    prompts = {k: tuple(v) for k, v in (d.get("prompts") or {}).items()} or None
    known = {
        "id",
        "kind",
        "label",
        "definition",
        "status",
        "tier",
        "sources",
        "poles",
        "chips",
        "prompts",
        "aat_id",
        "wikidata_id",
    }
    return Concept(
        id=d["id"],
        kind=d["kind"],
        label=Text.from_dict(d.get("label")),
        definition=Text.from_dict(d.get("definition")),
        status=d.get("status", "draft"),
        tier=d.get("tier", "M"),
        sources=tuple(d.get("sources") or ()),
        poles=poles,
        chips=chips,
        prompts=prompts,
        aat_id=d.get("aat_id"),
        wikidata_id=d.get("wikidata_id"),
        extra={k: v for k, v in d.items() if k not in known},
    )


def _reference_from_dict(d: dict[str, Any]) -> Reference:
    r = d["rights"]
    return Reference(
        id=d["id"],
        source=d["source"],
        source_url=d.get("source_url", ""),
        title=d.get("title", ""),
        creator=d.get("creator", ""),
        date_start=d.get("date_start"),
        date_end=d.get("date_end"),
        stratum=d["stratum"],
        image=dict(d.get("image") or {}),
        rights=Rights(
            license=r["license"],
            storable=bool(r["storable"]),
            displayable=bool(r["displayable"]),
            ai_analyzable=bool(r["ai_analyzable"]),
            evidence_url=r.get("evidence_url", ""),
            checked_at=r.get("checked_at", ""),
            author=r.get("author", "") or "",
            license_url=r.get("license_url", "") or "",
            attribution=r.get("attribution", "") or "",
        ),
        institution_terms={k: tuple(v) for k, v in (d.get("institution_terms") or {}).items()},
        concepts=tuple(d.get("concepts") or ()),
        row=int(d["row"]),
    )


@dataclass
class Release:
    path: Path
    manifest: dict[str, Any]
    concepts: dict[str, Concept]
    relations: list[Relation]
    references: list[Reference]
    attributes: NDArray[np.float32]
    attribute_infos: list[AttributeInfo]
    style: NDArray[np.float32]
    sim: NDArray[np.float32]
    attr_directions: NDArray[np.float32]
    palettes: NDArray[np.float32]
    pairs: list[Pair]
    chips: dict[str, tuple[Chip, ...]]
    seeds: list[list[str]]
    applications_web: dict[str, Any]
    _cache: dict[str, Any] = field(default_factory=dict, repr=False)

    # ---- 기본 조회 -------------------------------------------------
    @property
    def version(self) -> str:
        return str(self.manifest["version"])

    @cached_property
    def ref_index(self) -> dict[str, int]:
        return {r.id: r.row for r in self.references}

    @cached_property
    def attribute_ids(self) -> list[str]:
        return [a.id for a in self.attribute_infos]

    @cached_property
    def attribute_column(self) -> dict[str, int]:
        return {a.id: a.column for a in self.attribute_infos}

    @cached_property
    def attribute_info(self) -> dict[str, AttributeInfo]:
        return {a.id: a for a in self.attribute_infos}

    @cached_property
    def pair_index(self) -> dict[str, Pair]:
        return {p.id: p for p in self.pairs}

    @cached_property
    def strata(self) -> NDArray[np.str_]:
        return np.array([r.stratum for r in self.references])

    @cached_property
    def displayable(self) -> NDArray[np.bool_]:
        return np.array([r.rights.displayable for r in self.references], dtype=bool)

    @cached_property
    def style_names(self) -> list[str]:
        """양식 개념의 모든 이름(양 언어). 평가 중 노출 검사에 쓴다."""
        names: set[str] = set()
        for c in self.concepts.values():
            if c.kind == "style":
                for t in (c.label.ko, c.label.en):
                    if t.strip():
                        names.add(t.strip())
        for r in self.references:
            for t in r.institution_terms.get("style", ()):
                if t.strip():
                    names.add(t.strip())
        return sorted(names)

    def concept(self, concept_id: str) -> Concept | None:
        return self.concepts.get(concept_id)

    def reference(self, reference_id: str) -> Reference | None:
        i = self.ref_index.get(reference_id)
        return None if i is None else self.references[i]

    # ---- 계산 캐시 (릴리스 내용의 순수 함수) ----------------------
    def cosine(self) -> NDArray[np.float64]:
        if "cos" not in self._cache:
            s = self.style.astype(np.float64)
            self._cache["cos"] = s @ s.T
        return self._cache["cos"]

    def base_kernel(self, length_scale: float) -> NDArray[np.float64]:
        key = f"k0:{length_scale:.6f}"
        if key not in self._cache:
            self._cache[key] = np.exp(-(1.0 - self.cosine()) / length_scale)
        return self._cache[key]

    def sim64(self) -> NDArray[np.float64]:
        if "sim64" not in self._cache:
            self._cache["sim64"] = self.sim.astype(np.float64)
        return self._cache["sim64"]

    def cluster_threshold(self, percentile: float) -> float:
        key = f"thr:{percentile:.3f}"
        if key not in self._cache:
            n = self.sim.shape[0]
            iu = np.triu_indices(n, k=1)
            self._cache[key] = float(np.percentile(self.sim64()[iu], percentile))
        return self._cache[key]

    def measured_columns(self) -> list[int]:
        """계측(M) 등급이고 검수를 마친 속성의 열 번호. 값이 모든 참조에 있다."""
        if "mcols" not in self._cache:
            cols = []
            for info in self.attribute_infos:
                c = self.concept(info.id)
                if info.tier == "M" and c is not None and c.status == "reviewed":
                    cols.append(info.column)
            self._cache["mcols"] = cols
        return self._cache["mcols"]

    def attribute_gram(self) -> NDArray[np.float64]:
        """계측 속성 벡터의 내적 행렬. 대각 평균이 1이 되게 나눈다."""
        if "agram" not in self._cache:
            a = self.centered_attributes()[:, self.measured_columns()]
            g = a @ a.T
            d = float(np.mean(np.diag(g))) if g.size else 0.0
            self._cache["agram"] = g / d if d > 0 else g
        return self._cache["agram"]

    def attribute_sqdist(self) -> NDArray[np.float64]:
        """계측 속성 벡터 사이 거리의 제곱. 속성 12개 기준 크기로 맞춘다."""
        if "asq" not in self._cache:
            cols = self.measured_columns()
            a = self.centered_attributes()[:, cols]
            sq = (a * a).sum(axis=1)
            d2 = np.clip(sq[:, None] + sq[None, :] - 2.0 * (a @ a.T), 0.0, None)
            self._cache["asq"] = d2 * (12.0 / len(cols)) if cols else d2
        return self._cache["asq"]

    def centered_attributes(self) -> NDArray[np.float64]:
        if "ac" not in self._cache:
            a = self.attributes.astype(np.float64) - 0.5
            self._cache["ac"] = np.nan_to_num(a, nan=0.0)
        return self._cache["ac"]


def verify_hashes(path: Path, manifest: dict[str, Any]) -> list[str]:
    """manifest의 해시와 실제 파일을 대조해 어긋난 파일 이름을 돌려준다."""
    bad: list[str] = []
    for name, digest in sorted((manifest.get("files") or {}).items()):
        p = path / name
        if not p.exists() or sha256_file(p) != digest:
            bad.append(name)
    return bad


def load_release(path: str | Path, *, verify: bool = True) -> Release:
    path = Path(path)
    manifest_path = path / "manifest.json"
    if not manifest_path.exists():
        raise ReleaseError(f"manifest.json이 없습니다: {path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if verify:
        bad = verify_hashes(path, manifest)
        if bad:
            raise ReleaseError(f"릴리스 해시가 맞지 않습니다: {', '.join(bad[:10])}")

    concepts_raw = json.loads((path / "concepts.json").read_text(encoding="utf-8"))
    concepts = {c["id"]: _concept_from_dict(c) for c in concepts_raw}
    relations = [
        Relation(
            id=r["id"],
            type=r["type"],
            source=r["from"],
            target=r["to"],
            tier=r.get("tier", ""),
            sources=tuple(r.get("sources") or ()),
            params=r.get("params"),
        )
        for r in json.loads((path / "relations.json").read_text(encoding="utf-8"))
    ]
    references: list[Reference] = []
    with (path / "references.jsonl").open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                references.append(_reference_from_dict(json.loads(line)))
    references.sort(key=lambda r: r.row)

    tiers = json.loads((path / "attribute_tiers.json").read_text(encoding="utf-8"))
    infos = [
        AttributeInfo(
            id=a["id"],
            column=int(a["column"]),
            tier=a["tier"],
            method=a.get("method", ""),
            status=a.get("status", "draft"),
            r2=a.get("r2"),
        )
        for a in tiers["attributes"]
    ]
    infos.sort(key=lambda a: a.column)

    pairs = [
        Pair(
            id=p["id"],
            a=p["a"],
            b=p["b"],
            attribute=p["attribute"],
            delta=float(p["delta"]),
            style_distance=float(p["style_distance"]),
            tier=p.get("tier", "M"),
        )
        for p in json.loads((path / "pairs.json").read_text(encoding="utf-8"))
    ]
    chips_raw = json.loads((path / "chips.json").read_text(encoding="utf-8"))
    chips = {
        rid: tuple(
            Chip(attribute=c["attribute"], pole=c["pole"], text=Text.from_dict(c["text"])) for c in lst
        )
        for rid, lst in chips_raw.items()
    }
    seeds = json.loads((path / "seeds.json").read_text(encoding="utf-8"))
    apps = json.loads((path / "applications.web.json").read_text(encoding="utf-8"))

    def npy(name: str) -> NDArray[np.float32]:
        return np.load(path / name, allow_pickle=False)

    return Release(
        path=path,
        manifest=manifest,
        concepts=concepts,
        relations=relations,
        references=references,
        attributes=npy("attributes.npy"),
        attribute_infos=infos,
        style=npy("style.npy"),
        sim=npy("sim.npy"),
        attr_directions=npy("attr_directions.npy"),
        palettes=npy("palettes.npy"),
        pairs=pairs,
        chips=chips,
        seeds=seeds,
        applications_web=apps,
    )
