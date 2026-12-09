"""디자인 토큰 (Design Tokens Format Module 2025.10)과 CSS 변수 파일."""

from __future__ import annotations

from typing import Any

import numpy as np

from engine.guide.palette import Palette
from engine.guide.rules import RuleValue

EXT = "taste.eyegot"
COLOR_ROLES = ("background", "surface", "text", "text-muted", "border", "accent", "on-accent")

# 규칙에 없는 토큰의 중립 기본값. 취향 근거가 없다는 표시와 함께 나간다.
DEFAULTS: dict[str, tuple[Any, str]] = {
    "space.unit": (4, "px"),
    "motion.easing": ([0.2, 0.0, 0.0, 1.0], "cubic-bezier"),
}


def _color_value(rgb: np.ndarray, alpha: float | None = None) -> dict[str, Any]:
    comps = [round(float(x), 4) for x in np.clip(rgb, 0, 1)]
    hexv = "#{:02X}{:02X}{:02X}".format(*[int(round(x * 255)) for x in np.clip(rgb, 0, 1)])
    out: dict[str, Any] = {"colorSpace": "srgb", "components": comps, "hex": hexv}
    if alpha is not None:
        out["alpha"] = round(alpha, 3)
    return out


def _dim(value: float, unit: str = "px") -> dict[str, Any]:
    v = float(value)
    return {"value": int(v) if v.is_integer() else round(v, 3), "unit": unit}


def _ext(**kw: Any) -> dict[str, Any]:
    return {EXT: {k: v for k, v in kw.items() if v is not None}}


def _rv_ext(rv: RuleValue, **extra: Any) -> dict[str, Any]:
    return _ext(
        rule=rv.rule,
        cluster=rv.cluster,
        tier=rv.tier if rv.from_taste else None,
        rule_status=rv.rule_status,
        from_taste=rv.from_taste,
        inputs=list(rv.inputs),
        percentiles={k: round(v, 4) for k, v in rv.percentiles.items()} or None,
        **extra,
    )


def _default_ext(name: str) -> dict[str, Any]:
    return _ext(rule=f"default.{name}", rule_status="default", from_taste=False)


def font_stack(fonts: dict[str, Any], category: str) -> tuple[list[str], list[str], dict[str, Any]]:
    cat = fonts["categories"][category]
    latin = cat["fonts"][0]["family"]
    korean = fonts["korean"][cat.get("korean", "sans")]["family"]
    generic = "serif" if cat.get("korean") == "serif" else "sans-serif"
    display = [latin, korean, generic]
    if category in {"high_contrast_serif", "slab_or_deco"}:
        body_latin = fonts["categories"]["humanist_sans"]["fonts"][0]["family"]
    else:
        body_latin = latin
    body = [body_latin, fonts["korean"]["sans"]["family"], "sans-serif"]
    return display, body, cat


def build_tokens(
    palette: Palette,
    rv: dict[str, RuleValue],
    fonts: dict[str, Any],
    primary_key: str,
) -> dict[str, Any]:
    t: dict[str, Any] = {}
    # ---- 색
    color: dict[str, Any] = {"$type": "color"}
    for role in COLOR_ROLES:
        sw = palette.swatches[role]
        refs = sw.references or palette.swatches["accent"].references
        color[role] = {
            "$value": _color_value(sw.rgb),
            "$extensions": _ext(
                rule=sw.rule,
                cluster=sw.cluster,
                references=list(refs),
                tier="M",
                adjusted=sw.adjusted,
                source_hex=sw.to_dict()["source_hex"],
                from_taste=True,
                rule_status="spec",
            ),
        }
    t["color"] = color
    # ---- 글꼴
    cat_rv = rv["font.display-category"]
    display, body, cat = font_stack(fonts, str(cat_rv.value))
    w_rv = rv["font.weight-display"]
    t["font"] = {
        "family-display": {
            "$type": "fontFamily",
            "$value": display,
            "$extensions": _rv_ext(cat_rv, category=cat_rv.value, category_label=cat["label"]),
        },
        "family-body": {
            "$type": "fontFamily",
            "$value": body,
            "$extensions": _rv_ext(cat_rv, category=cat_rv.value, role="body"),
        },
        "family-mono": {
            "$type": "fontFamily",
            "$value": [fonts["mono"]["family"], "monospace"],
            "$extensions": _default_ext("font.family-mono"),
        },
        "weight-display": {"$type": "fontWeight", "$value": int(w_rv.value), "$extensions": _rv_ext(w_rv)},
    }
    # ---- 글자 크기
    base_rv, scale_rv = rv["type.base"], rv["type.scale"]
    base, scale = float(base_rv.value), float(scale_rv.value)
    wd = int(w_rv.value)
    sizes = {
        "display": (base * scale**4, 1.08, wd),
        "heading": (base * scale**2, 1.2, min(max(wd, 500), 700)),
        "body": (base, 1.6, 400),
        "caption": (max(12.0, base / scale), 1.45, 400),
    }
    typ: dict[str, Any] = {
        "base": {"$type": "dimension", "$value": _dim(base), "$extensions": _rv_ext(base_rv)},
        "scale": {"$type": "number", "$value": scale, "$extensions": _rv_ext(scale_rv)},
    }
    for name, (size, lh, weight) in sizes.items():
        fam = display if name in {"display", "heading"} else body
        typ[name] = {
            "$type": "typography",
            "$value": {
                "fontFamily": fam,
                "fontSize": _dim(round(size, 1)),
                "fontWeight": weight,
                "letterSpacing": _dim(-0.02, "rem") if name == "display" else _dim(0),
                "lineHeight": lh,
            },
            "$extensions": _ext(
                rule="derived.type",
                cluster=primary_key if (base_rv.from_taste or scale_rv.from_taste) else None,
                from_taste=bool(base_rv.from_taste or scale_rv.from_taste),
                rule_status="spec",
                derived_from=["type.base", "type.scale", "font.weight-display"],
            ),
        }
    t["type"] = typ
    # ---- 간격
    t["space"] = {
        "$type": "dimension",
        "unit": {"$value": _dim(DEFAULTS["space.unit"][0]), "$extensions": _default_ext("space.unit")},
        "section": {
            "$value": _dim(float(rv["space.section"].value)),
            "$extensions": _rv_ext(rv["space.section"]),
        },
        "gap": {"$value": _dim(float(rv["space.gap"].value)), "$extensions": _rv_ext(rv["space.gap"])},
    }
    t["layout"] = {
        "measure": {
            "$type": "number",
            "$value": float(rv["layout.measure"].value),
            "$extensions": _rv_ext(rv["layout.measure"], unit="ch"),
        },
        "columns": {
            "$type": "number",
            "$value": int(rv["layout.columns"].value),
            "$extensions": _rv_ext(rv["layout.columns"]),
        },
    }
    t["radius"] = {
        "base": {
            "$type": "dimension",
            "$value": _dim(float(rv["radius.base"].value)),
            "$extensions": _rv_ext(rv["radius.base"]),
        }
    }
    bw = rv["border.width"]
    t["border"] = {
        "width": {"$type": "dimension", "$value": _dim(float(bw.value)), "$extensions": _rv_ext(bw)},
        "default": {
            "$type": "border",
            "$value": {"color": "{color.border}", "width": "{border.width}", "style": "solid"},
            "$extensions": _rv_ext(rv["border.strength"], strength=rv["border.strength"].value),
        },
    }
    level = int(rv["shadow.level"].value)
    txt = palette.swatches["text"].rgb
    shadow_layers = {
        0: [
            {
                "color": _color_value(txt, 0.0),
                "offsetX": _dim(0),
                "offsetY": _dim(0),
                "blur": _dim(0),
                "spread": _dim(0),
            }
        ],
        1: [
            {
                "color": _color_value(txt, 0.10),
                "offsetX": _dim(0),
                "offsetY": _dim(1),
                "blur": _dim(3),
                "spread": _dim(0),
            }
        ],
        2: [
            {
                "color": _color_value(txt, 0.08),
                "offsetX": _dim(0),
                "offsetY": _dim(2),
                "blur": _dim(6),
                "spread": _dim(0),
            },
            {
                "color": _color_value(txt, 0.06),
                "offsetX": _dim(0),
                "offsetY": _dim(12),
                "blur": _dim(32),
                "spread": _dim(-4),
            },
        ],
    }[max(0, min(2, level))]
    t["shadow"] = {
        "base": {
            "$type": "shadow",
            "$value": shadow_layers,
            "$extensions": _rv_ext(rv["shadow.level"], level=level),
        }
    }
    dur = rv["motion.duration"]
    t["motion"] = {
        "duration": {
            "$type": "duration",
            "$value": {"value": int(dur.value), "unit": "ms"},
            "$extensions": _rv_ext(dur),
        },
        "easing": {
            "$type": "cubicBezier",
            "$value": DEFAULTS["motion.easing"][0],
            "$extensions": _default_ext("motion.easing"),
        },
    }
    t["$extensions"] = {
        EXT: {
            "layout.align": rv["layout.align"].to_dict(),
            "color.accent-share": rv["color.accent-share"].to_dict(),
            "color.accent-hues": rv["color.accent-hues"].to_dict(),
            "brief.texture": rv["brief.texture"].to_dict(),
            "border.strength": rv["border.strength"].to_dict(),
        }
    }
    return t


def iter_tokens(tree: dict[str, Any], prefix: str = "") -> list[tuple[str, dict[str, Any], str | None]]:
    """(경로, 토큰, 상속된 $type). 경로는 'color.background'처럼 점으로 잇는다."""
    out: list[tuple[str, dict[str, Any], str | None]] = []

    def walk(node: dict[str, Any], path: str, inherited: str | None) -> None:
        typ = node.get("$type", inherited)
        if "$value" in node:
            out.append((path, node, typ))
            return
        for k, v in node.items():
            if k.startswith("$") or not isinstance(v, dict):
                continue
            walk(v, f"{path}.{k}" if path else k, typ)

    walk(tree, prefix, None)
    return out


def _resolve(tree: dict[str, Any], ref: str) -> Any:
    node: Any = tree
    for part in ref.strip("{}").split("."):
        node = node[part]
    return node["$value"]


def _css_value(tree: dict[str, Any], typ: str | None, value: Any) -> str:
    if isinstance(value, str):
        if value.startswith("{"):
            return f"var(--egt-{value.strip('{}').replace('.', '-')})"
        return value
    v: Any = value
    if typ == "color":
        if "alpha" in v:
            r, g, b = (int(round(c * 255)) for c in v["components"])
            return f"rgb({r} {g} {b} / {v['alpha']})"
        return v["hex"]
    if typ == "dimension":
        return f"{v['value']}{v['unit']}"
    if typ == "duration":
        return f"{v['value']}{v['unit']}"
    if typ == "fontFamily":
        return ", ".join(f'"{f}"' if " " in f else f for f in v)
    if typ == "cubicBezier":
        return "cubic-bezier({})".format(", ".join(str(x) for x in v))
    if typ == "shadow":
        layers = v if isinstance(v, list) else [v]
        return ", ".join(
            f"{_css_value(tree, 'dimension', s['offsetX'])} {_css_value(tree, 'dimension', s['offsetY'])} "
            f"{_css_value(tree, 'dimension', s['blur'])} {_css_value(tree, 'dimension', s['spread'])} {_css_value(tree, 'color', s['color'])}"
            for s in layers
        )
    return str(v)


def to_css(tree: dict[str, Any], selector: str = ":root") -> str:
    lines = [
        "/* eye got taste. 디자인 토큰 (Design Tokens Format Module 2025.10에서 생성) */",
        f"{selector} {{",
    ]
    for path, node, typ in iter_tokens(tree):
        name = "--egt-" + path.replace(".", "-")
        v = node["$value"]
        if typ == "typography":
            lines.append(f"  {name}-font-family: {_css_value(tree, 'fontFamily', v['fontFamily'])};")
            lines.append(f"  {name}-font-size: {_css_value(tree, 'dimension', v['fontSize'])};")
            lines.append(f"  {name}-font-weight: {v['fontWeight']};")
            lines.append(f"  {name}-line-height: {v['lineHeight']};")
            lines.append(f"  {name}-letter-spacing: {_css_value(tree, 'dimension', v['letterSpacing'])};")
        elif typ == "border":
            lines.append(
                f"  {name}: {_css_value(tree, 'dimension', _resolve(tree, v['width']))} {v['style']} {_css_value(tree, 'color', v['color'])};"
            )
        elif path == "layout.measure":
            lines.append(f"  {name}: {v}ch;")
        else:
            lines.append(f"  {name}: {_css_value(tree, typ, v)};")
    lines.append("}")
    return "\n".join(lines) + "\n"
