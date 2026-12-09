"""VLM 단계: 드라이런은 키와 네트워크 없이 동작, 허가 없이 실행하면 0이 아닌 값으로 끝남, 녹화된 응답 파싱."""

from __future__ import annotations

import json
import socket

import pytest

from engine.release import Release
from pipeline import vlm
from tests.conftest import FIXTURE


@pytest.fixture()
def no_network(monkeypatch):
    calls = []

    def guard(*a, **k):
        calls.append(a)
        raise AssertionError("네트워크 요청이 있었습니다")

    monkeypatch.setattr(socket.socket, "connect", guard)
    monkeypatch.setattr(socket, "create_connection", guard)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return calls


def test_dry_run_prints_estimate_without_key_or_network(no_network, capsys) -> None:
    assert vlm.main(dry_run=True, release=str(FIXTURE), images=1000) == 0
    out = capsys.readouterr().out
    assert "요청 1000건" in out and "달러" in out
    assert no_network == []


def test_refuses_without_approval(no_network, monkeypatch) -> None:
    monkeypatch.delenv("EGT_VLM_APPROVAL", raising=False)
    assert vlm.main(dry_run=False, release=str(FIXTURE)) != 0
    assert no_network == []


def test_estimate_numbers(fixture_release: Release) -> None:
    e = vlm.estimate(fixture_release, 1000)
    lo, hi = e["cost_usd"]["batch"]
    assert 0 < lo < hi
    assert e["targets"] and all(t.startswith(("attr.", "perception.")) for t in e["targets"])


def test_recorded_response_parse_and_vocabulary(fixture_release: Release) -> None:
    ts = vlm.targets(fixture_release)
    good = json.dumps({t.id: "high" if i % 2 else "low" for i, t in enumerate(ts)})
    assert set(vlm.parse(good, ts)) == {t.id for t in ts}
    bad = json.loads(good)
    bad[ts[0].id] = "very ornate"
    with pytest.raises(vlm.VocabularyError):
        vlm.parse(json.dumps(bad), ts)
    extra = {**json.loads(good), "style.bauhaus": "high"}
    with pytest.raises(vlm.VocabularyError):
        vlm.parse(json.dumps(extra), ts)
    with pytest.raises(vlm.VocabularyError):
        vlm.parse("not json", ts)


def test_request_uses_structured_output(fixture_release: Release) -> None:
    ts = vlm.targets(fixture_release)
    p = vlm.request_params("AAAA", "image/webp", ts)
    assert p["model"] == "claude-opus-5-5"
    fmt = p["output_config"]["format"]
    assert fmt["type"] == "json_schema" and fmt["schema"]["additionalProperties"] is False
