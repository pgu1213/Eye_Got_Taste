"""평가 중 경로(next, interim, history, 세션 상태)에 양식 이름이 0건."""

from __future__ import annotations

from api.testing import rating_phase_texts
from engine.release import Release
from tests.conftest import FIXTURE


def test_no_style_names_during_rating(fixture_release: Release) -> None:
    texts = rating_phase_texts(FIXTURE, steps=45)
    assert len(texts) > 45
    names = set()
    for c in fixture_release.concepts.values():
        if c.kind == "style":
            names.update({c.id, c.label.ko, c.label.en})
    for ref in fixture_release.references:
        names.update(ref.institution_terms.get("style", ()))
    names = {n for n in names if len(n) >= 3}
    hits = [(n, i) for i, t in enumerate(texts) for n in names if n.lower() in t.lower()]
    assert hits == []
