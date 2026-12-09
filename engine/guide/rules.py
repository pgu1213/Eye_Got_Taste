"""적용 규칙: 군집의 속성 평균 백분위를 토큰 값으로 옮긴다 (applications.web.json).

군집 설명에 쓰일 만큼 효과가 있는 속성(|평균 백분위 − 0.5| ≥ 0.2, 같은 쪽 비율 ≥ 0.7)만 규칙에 넣는다.
나머지는 중립 기본값을 쓰고 '취향 근거 없음, 기본값'으로 표시한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from engine.config import EngineConfig
from engine.release import Release


@dataclass(frozen=True)
class AttrSignal:
    id: str
    mean: float
    effect: float
    agree: float
    n: int
    tier: str
    used: bool


@dataclass(frozen=True)
class RuleValue:
    token: str
    value: Any
    unit: str | None
    rule: str
    inputs: tuple[str, ...]
    cluster: str | None
    tier: str | None
    rule_status: str
    from_taste: bool
    percentiles: dict[str, float]
    rationale: dict[str, str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "token": self.token,
            "value": self.value,
            "unit": self.unit,
            "rule": self.rule,
            "inputs": list(self.inputs),
            "cluster": self.cluster,
            "tier": self.tier,
            "rule_status": self.rule_status,
            "from_taste": self.from_taste,
            "percentiles": {k: round(v, 4) for k, v in self.percentiles.items()},
            "rationale": dict(self.rationale),
        }


def rule_outputs(rule: dict[str, Any]) -> list[dict[str, Any]]:
    if "outputs" in rule:
        return list(rule["outputs"])
    return [{"token": rule["output"], "mapping": rule["mapping"]}]


def rule_inputs(rule: dict[str, Any]) -> list[str]:
    if "inputs" in rule:
        return list(rule["inputs"])
    return [rule["input"]]


def signals(
    release: Release, rows: list[int], weights: list[float], config: EngineConfig
) -> dict[str, AttrSignal]:
    out: dict[str, AttrSignal] = {}
    w = np.asarray(weights, dtype=np.float64)
    for info in release.attribute_infos:
        concept = release.concept(info.id)
        vals = release.attributes[rows, info.column].astype(np.float64)
        ok = ~np.isnan(vals)
        if ok.sum() < config.describe_min_values or np.sum(w[ok]) <= 0:
            continue
        mean = float(np.sum(vals[ok] * w[ok]) / np.sum(w[ok]))
        effect = mean - 0.5
        same = vals[ok] > 0.5 if effect > 0 else vals[ok] < 0.5
        agree = float(np.mean(same))
        reviewed = concept is not None and concept.status == "reviewed"
        used = reviewed and abs(effect) >= config.describe_min_effect and agree >= config.describe_min_agree
        out[info.id] = AttrSignal(info.id, mean, effect, agree, int(ok.sum()), info.tier, used)
    return out


def _round_to(x: float, step: float) -> float | int:
    if step <= 0:
        return x
    v = round(x / step) * step
    if float(step).is_integer() and float(v).is_integer():
        return int(round(v))
    decimals = max(0, len(str(step).split(".")[1]) if "." in str(step) else 0)
    return round(v, decimals)


def evaluate(mapping: dict[str, Any], values: list[float | None]) -> Any:
    """values의 None은 '근거 없음'. 모두 None이면 중립 기본값."""
    t = mapping["type"]
    if t == "piecewise_linear":
        pts = mapping["points"]
        x = values[0]
        if x is None:
            if "neutral" in mapping:
                return mapping["neutral"]
            x = 0.5
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        y = float(np.interp(x, xs, ys))
        return _round_to(y, float(mapping.get("round", 0)))
    if t == "quadrant":
        if all(v is None for v in values):
            return mapping["neutral"]
        split = float(mapping.get("split", 0.5))
        a = "high" if (values[0] is not None and values[0] >= split) else "low"
        b = "high" if (len(values) > 1 and values[1] is not None and values[1] >= split) else "low"
        return mapping["categories"][f"{a}_{b}"]
    if t == "threshold":
        x = values[0]
        if x is None:
            return mapping["neutral"]
        for bound, label in mapping["bands"]:
            if x <= bound:
                return label
        return mapping["bands"][-1][1]
    if t == "flag":
        x = values[0]
        return bool(x is not None and x >= float(mapping["min"]))
    raise ValueError(f"알 수 없는 사상 형식: {t}")


def apply_rules(app: dict[str, Any], sig: dict[str, AttrSignal], cluster_key: str) -> dict[str, RuleValue]:
    out: dict[str, RuleValue] = {}
    for rule in app.get("rules", []):
        inputs = rule_inputs(rule)
        used = [sig[i] for i in inputs if i in sig and sig[i].used]
        vals: list[float | None] = [sig[i].mean if (i in sig and sig[i].used) else None for i in inputs]
        from_taste = bool(used)
        tiers = sorted({s.tier for s in used})
        tier = "A" if "A" in tiers else (tiers[0] if tiers else None)
        for o in rule_outputs(rule):
            m = o["mapping"]
            out[o["token"]] = RuleValue(
                token=o["token"],
                value=evaluate(m, vals),
                unit=m.get("unit"),
                rule=rule["id"],
                inputs=tuple(inputs),
                cluster=cluster_key if from_taste else None,
                tier=tier,
                rule_status=rule.get("status", "draft"),
                from_taste=from_taste,
                percentiles={s.id: s.mean for s in used},
                rationale=dict(rule.get("rationale", {})),
            )
    return out
