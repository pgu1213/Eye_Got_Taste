"""공용 픽스처: 견본 릴리스(없으면 만든다)와 속도 검사용 1,000장 가짜 릴리스."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from engine.release import Release, load_release
from engine.types import AttributeInfo, Chip, Concept, Reference, Rights, Text

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "data" / "release" / "fixture"


@pytest.fixture(scope="session")
def fixture_release() -> Release:
    if not (FIXTURE / "manifest.json").exists():
        from pipeline.fixture import build_fixture

        build_fixture(FIXTURE)
    return load_release(FIXTURE)


def family_of(reference_id: str) -> int:
    """견본 참조의 가족 번호 (생성 순서대로 15장씩)."""
    return (int(reference_id.split(":")[1]) - 1) // 15


def make_big_release(
    n: int = 1000, centers: int = 20, dim: int = 48, seed: int = 0
) -> tuple[Release, np.ndarray]:
    """속도 검사용: 군집 구조가 있는 1,000장 가짜 릴리스 (파일 없이 메모리에서)."""
    rng = np.random.default_rng(seed)
    c = rng.normal(size=(centers, dim))
    lab = rng.integers(0, centers, size=n)
    x = c[lab] + rng.normal(scale=0.6, size=(n, dim))
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    cos = x @ x.T
    cc = cos.copy()
    np.fill_diagonal(cc, -np.inf)
    r = np.sort(cc, axis=1)[:, -10:].mean(axis=1)
    sim = 2 * cos - r[:, None] - r[None, :]
    k = 17
    attrs = rng.random((n, k)).astype(np.float32)
    infos = [
        AttributeInfo(id=f"attr.t.a{j:02d}", column=j, tier="M", method="x", status="reviewed")
        for j in range(k)
    ]
    concepts = {
        a.id: Concept(
            id=a.id,
            kind="attribute",
            label=Text(a.id, a.id),
            definition=Text("d", "d"),
            status="reviewed",
            tier="M",
            sources=({"type": "measured"},),
            poles={"low": Text("낮음", "low"), "high": Text("높음", "high")},
            chips={"low": Text("낮아서", "low"), "high": Text("높아서", "high")},
        )
        for a in infos
    }
    strata = [
        "painting",
        "print",
        "drawing",
        "textile",
        "design",
        "architecture",
        "photograph",
        "poster_book",
    ]
    refs = [
        Reference(
            id=f"t:{i:04d}",
            source="test",
            source_url="",
            title="",
            creator="",
            date_start=None,
            date_end=None,
            stratum=strata[i % 8],
            image={},
            rights=Rights("CC0", True, True, True, "", ""),
            institution_terms={},
            concepts=(),
            row=i,
        )
        for i in range(n)
    ]
    chips = {
        ref.id: tuple(Chip(attribute=infos[j].id, pole="high", text=Text("높아서", "high")) for j in range(4))
        for ref in refs
    }
    seeds = [[refs[(s * 37 + i * 83) % n].id for i in range(12)] for s in range(5)]
    return Release(
        path=Path("."),
        manifest={"version": "big-test"},
        concepts=concepts,
        relations=[],
        references=refs,
        attributes=attrs,
        attribute_infos=infos,
        style=x.astype(np.float32),
        sim=sim.astype(np.float32),
        attr_directions=np.zeros((k, dim), dtype=np.float32),
        palettes=np.zeros((n, 8, 4), dtype=np.float32),
        pairs=[],
        chips=chips,
        seeds=seeds,
        applications_web={"rules": []},
    ), lab
