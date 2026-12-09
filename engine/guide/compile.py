"""가이드 컴파일러 입구: 승인된 프로필 버전의 스냅숏, 주 군집, 선택 보조 군집, 분야 → 토큰, CSS, 가이드 본문,
요청서 네 벌, 근거 표, 검증 결과. 순수 함수이며 같은 입력이면 같은 결과(V5)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from engine.config import EngineConfig
from engine.guide.brief import render_briefs, render_guide
from engine.guide.palette import build_palette
from engine.guide.rules import apply_rules, signals
from engine.guide.tokens import build_tokens as _build_tokens
from engine.guide.tokens import iter_tokens, to_css
from engine.release import Release

TIER_KO = {"M": "계측", "C": "기관 기록", "A": "AI 추정", "H": "전문가 합의"}
TIER_EN = {"M": "measured", "C": "institution record", "A": "AI estimate", "H": "expert agreement"}


class GuideInputError(ValueError):
    pass


@dataclass
class GuideResult:
    tokens: dict[str, Any]
    css: str
    guide_md: str
    briefs: dict[str, dict[str, str]]
    evidence: list[dict[str, Any]]
    context: dict[str, Any]
    validation: list[dict[str, Any]]
    content_hash: str

    @property
    def passed(self) -> bool:
        return all(v["passed"] for v in self.validation)


def canonical(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _cluster(snapshot: dict[str, Any], key: str) -> dict[str, Any]:
    for c in snapshot.get("clusters", []):
        if c["key"] == key:
            return c
    raise GuideInputError(f"스냅숏에 묶음 {key}가 없습니다")


def _rows(release: Release, block: dict[str, Any]) -> tuple[list[int], list[float]]:
    idx = release.ref_index
    rows, ws = [], []
    for m in block.get("members", []):
        r = idx.get(m["reference_id"])
        if r is None:
            continue
        rows.append(r)
        ws.append(float(m.get("weight", 1.0)))
    if not rows:
        raise GuideInputError(f"묶음 {block['key']}에 릴리스에 있는 근거 이미지가 없습니다")
    return rows, ws


def _strip_ext(node: Any) -> Any:
    if isinstance(node, dict):
        return {k: _strip_ext(v) for k, v in node.items() if k != "$extensions"}
    return node


def _value_text(node: dict[str, Any], typ: str | None, tree: dict[str, Any] | None = None) -> str:
    v = node["$value"]
    unit = node.get("$extensions", {}).get("taste.eyegot", {}).get("unit")
    if unit and typ == "number":
        return f"{v}{unit}"
    if typ == "color":
        return v["hex"]
    if typ == "dimension":
        return f"{v['value']}{v['unit']}"
    if typ == "duration":
        return f"{v['value']}{v['unit']}"
    if typ == "fontFamily":
        return ", ".join(v)
    if typ == "typography":
        return f"{v['fontSize']['value']}{v['fontSize']['unit']} / {v['lineHeight']} / {v['fontWeight']}"
    if typ == "cubicBezier":
        return "cubic-bezier(" + ", ".join(str(x) for x in v) + ")"
    if typ == "shadow":
        return "없음" if all(s["color"].get("alpha", 1) == 0 for s in v) else f"{len(v)}겹"
    if typ == "border":

        def res(x: Any, t: str) -> str:
            if isinstance(x, str) and x.startswith("{") and tree is not None:
                n: Any = tree
                for part in x.strip("{}").split("."):
                    n = n[part]
                return _value_text(n, t, tree)
            return str(x)

        return f"{v['style']} {res(v['width'], 'dimension')} {res(v['color'], 'color')}"
    return str(v)


def evidence_table(
    release: Release, tokens: dict[str, Any], signals_by_cluster: dict[str, Any]
) -> list[dict[str, Any]]:
    rows = []
    for path, node, typ in iter_tokens(tokens):
        ext = node.get("$extensions", {}).get("taste.eyegot", {})
        attrs = []
        for a in ext.get("inputs", []) or []:
            c = release.concept(a)
            sig = signals_by_cluster.get(ext.get("cluster") or "", {}).get(a)
            if c is None or sig is None or not sig.used:
                continue
            pole = "high" if sig.effect > 0 else "low"
            attrs.append(
                {
                    "id": a,
                    "label": c.label.to_dict(),
                    "pole_label": c.poles[pole].to_dict() if c.poles else c.label.to_dict(),
                    "percentile": round(sig.mean, 3),
                    "tier": sig.tier,
                }
            )
        rows.append(
            {
                "token": path,
                "type": typ,
                "value": _value_text(node, typ, tokens),
                "rule": ext.get("rule"),
                "cluster": ext.get("cluster"),
                "tier": ext.get("tier"),
                "from_taste": bool(ext.get("from_taste")),
                "rule_status": ext.get("rule_status"),
                "references": list(ext.get("references", []) or []),
                "adjusted": ext.get("adjusted"),
                "source_hex": ext.get("source_hex"),
                "attributes": attrs,
            }
        )
    return rows


def compile_guide(
    release: Release,
    snapshot: dict[str, Any],
    primary_key: str,
    secondary_key: str | None,
    config: EngineConfig,
    *,
    domain: str = "domain.web",
    version_label: str = "",
    validate: bool = True,
) -> GuideResult:
    if domain != "domain.web":
        raise GuideInputError("1차에서는 웹·앱 분야만 가이드를 만듭니다")
    if secondary_key == primary_key:
        secondary_key = None
    prim = _cluster(snapshot, primary_key)
    sec = _cluster(snapshot, secondary_key) if secondary_key else None
    p_rows, p_ws = _rows(release, prim)
    sig_p = signals(release, p_rows, p_ws, config)
    sigs = {primary_key: sig_p}
    rv = apply_rules(release.applications_web, sig_p, primary_key)
    sec_part = None
    if sec is not None:
        s_rows, s_ws = _rows(release, sec)
        sigs[sec["key"]] = signals(release, s_rows, s_ws, config)
        sec_part = (sec["key"], s_rows, s_ws)
    border_strength = float(rv["border.strength"].value)
    palette = build_palette(
        release.palettes,
        [r.id for r in release.references],
        (primary_key, p_rows, p_ws),
        sec_part,
        border_strength,
    )
    tokens = _build_tokens(palette, rv, release.applications_web["fonts"], primary_key)
    css = to_css(tokens)
    ev = evidence_table(release, tokens, sigs)
    ctx = brief_context(release, snapshot, prim, sec, tokens, ev, rv, palette.to_dict(), version_label)
    guide_md = render_guide(ctx)
    briefs = render_briefs(ctx)
    body = {"tokens": tokens, "css": css, "guide_md": guide_md, "briefs": briefs}
    h = hashlib.sha256(canonical(body).encode("utf-8")).hexdigest()
    result = GuideResult(tokens, css, guide_md, briefs, ev, ctx, [], h)
    if validate:
        from engine.guide.validate import run_all

        result.validation = run_all(
            release,
            snapshot,
            result,
            lambda: compile_guide(
                release,
                snapshot,
                primary_key,
                secondary_key,
                config,
                domain=domain,
                version_label=version_label,
                validate=False,
            ),
        )
    return result


def _attr_lines(release: Release, block: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for a in block.get("attributes", []):
        c = release.concept(a["id"])
        if c is None or c.status != "reviewed":
            continue
        out.append(
            {
                "id": a["id"],
                "label": a["label"],
                "pole_label": a["pole_label"],
                "tier": a["tier"],
                "tier_ko": TIER_KO.get(a["tier"], a["tier"]),
                "tier_en": TIER_EN.get(a["tier"], a["tier"]),
                "ai": a["tier"] == "A",
                "effect": a["effect"],
                "agree": round(float(a.get("agree_share", 0)) * 100),
                "n": a.get("n", 0),
            }
        )
    return out


def _block_info(release: Release, block: dict[str, Any]) -> dict[str, Any]:
    styles = []
    for s in block.get("style_concepts", []):
        c = release.concept(s["id"])
        if c is None or c.status != "reviewed":
            continue
        styles.append(
            {
                **s,
                "aat_url": f"http://vocab.getty.edu/page/aat/{str(c.aat_id).removeprefix('aat:')}"
                if c.aat_id
                else None,
            }
        )
    members = sorted(
        block.get("members", []),
        key=lambda m: (-m.get("rating", 0), -float(m.get("weight", 0)), m["reference_id"]),
    )
    refs = []
    for m in members[:8]:
        r = release.reference(m["reference_id"])
        if r is None:
            continue
        refs.append(
            {
                "id": r.id,
                "title": r.title,
                "creator": r.creator,
                "source": r.source,
                "url": r.source_url,
                "license": r.rights.license,
                "rating": m.get("rating"),
            }
        )
    return {
        "key": block["key"],
        "title": block["title"],
        "strength": block["strength"],
        "display_tier": block["display_tier"],
        "size": block.get("size", len(block.get("members", []))),
        "attributes": _attr_lines(release, block),
        "styles": styles,
        "references": refs,
        "reasons": [
            {
                "attribute": r["attribute"],
                "pole": r["pole"],
                "count": r["count"],
                "pole_label": r["pole_label"],
            }
            for r in block.get("reasons", [])
            if (c := release.concept(r["attribute"])) is not None and c.status == "reviewed"
        ],
    }


def _extra_line(release: Release, d: dict[str, Any]) -> dict[str, Any]:
    """토큰이 아닌 규칙 값(정렬, 질감, 강조색 면적)을 토큰 줄과 같은 모양으로."""
    labels = []
    for a in d.get("percentiles", {}):
        c = release.concept(a)
        if c is not None and c.poles:
            pole = "high" if d["percentiles"][a] >= 0.5 else "low"
            labels.append(c.poles[pole].to_dict())
    return {
        **d,
        "default": not d.get("from_taste", False),
        "draft": d.get("rule_status") == "draft",
        "ai": d.get("tier") == "A",
        "taste_ko": ", ".join(x["ko"] for x in labels),
        "taste_en": ", ".join(x["en"] for x in labels),
    }


def brief_context(
    release: Release,
    snapshot: dict[str, Any],
    prim: dict[str, Any],
    sec: dict[str, Any] | None,
    tokens: dict[str, Any],
    evidence: list[dict[str, Any]],
    rv: dict[str, Any],
    palette: dict[str, Any],
    version_label: str,
) -> dict[str, Any]:
    extras = tokens.get("$extensions", {}).get("taste.eyegot", {})
    avoid = [_block_info(release, a) for a in snapshot.get("avoid", [])]
    lines = []
    for e in evidence:
        lines.append(
            {
                **e,
                "draft": e["rule_status"] == "draft",
                "default": not e["from_taste"],
                "tier_ko": TIER_KO.get(e["tier"] or "", ""),
                "tier_en": TIER_EN.get(e["tier"] or "", ""),
                "ai": e["tier"] == "A",
                "taste_ko": ", ".join(a["pole_label"]["ko"] for a in e["attributes"]),
                "taste_en": ", ".join(a["pole_label"]["en"] for a in e["attributes"]),
            }
        )
    tok = {e["token"]: e for e in lines}
    align = _extra_line(release, extras.get("layout.align", {}))
    texture = _extra_line(release, extras.get("brief.texture", {}))
    return {
        "version_label": version_label,
        "kb_version": release.version,
        "primary": _block_info(release, prim),
        "secondary": _block_info(release, sec) if sec else None,
        "avoid": avoid,
        "lines": lines,
        "tok": tok,
        "colors": [
            tok[f"color.{r}"]
            for r in ("background", "surface", "text", "text-muted", "border", "accent", "on-accent")
        ],
        "palette": palette,
        "align": align,
        "texture": texture,
        "accent_share": _extra_line(release, extras.get("color.accent-share", {})),
        "accent_hues": _extra_line(release, extras.get("color.accent-hues", {})),
        "font_category": tokens["font"]["family-display"]["$extensions"]["taste.eyegot"].get(
            "category_label", {}
        ),
        "defaults": [e for e in lines if e["default"]],
        "drafts": [e for e in lines if e["draft"] and not e["default"]],
        "contrast": {
            k: v
            for k, v in (
                palette["swatches"]["text"]["checks"]
                | {
                    "accent": palette["swatches"]["accent"]["checks"].get("contrast_vs_background", 0),
                    "on_accent": palette["swatches"]["on-accent"]["checks"].get("contrast_vs_accent", 0),
                    "muted": palette["swatches"]["text-muted"]["checks"].get("contrast_vs_background", 0),
                }
            ).items()
        },
        "tokens_json": json.dumps(
            _strip_ext({k: v for k, v in tokens.items() if not k.startswith("$")}),
            ensure_ascii=False,
            indent=1,
            sort_keys=True,
        ),
        "rv": {k: v.to_dict() for k, v in rv.items()},
    }
