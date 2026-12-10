"""실험 S: 디자인 전이 정확도 (지식이 맞나 / 취향을 설명하나 / 적용한 디자인이 맞나를 나눠 잰다).

웹 규칙(applications.web.json, REALIZED_BY)이 정한 토큰만 바꾼 통제된 HTML/CSS 화면을 그려서,
KB와 같은 계측 코드(pipeline/measure.py)로 속성을 재고 KB 백분위로 옮긴다. 렌더 화면은 연구용 합성
자극이고 KB 참조에 넣지 않는다.

1부 (지식): 규칙 하나의 입력만 0→1로 바꿔 그 규칙이 겨냥한 속성이 같은 방향으로 움직이는지.
2부 (적용): 가상 사용자 세션 → 이유(특징 모델 확정) 또는 지금 가이드 경로(좋아요 군집 백분위) →
규칙 → 화면 → 계측 → 사용자의 진짜 속성 가중치로 중립 화면보다 나아졌는지.

python -m eval.simulator.design_transfer <릴리스> --images <이미지 폴더> [--users 120] [--workers 4]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray
from PIL import Image

from engine.config import DEFAULT_CONFIG
from engine.guide.rules import evaluate, rule_inputs, rule_outputs, signals
from engine.hypothesis import feature_space, fit_hypotheses
from engine.release import Release, image_key
from engine.session import analyze
from eval.simulator.core import run_session
from eval.simulator.fair import _release, paired_ci, spearman
from eval.simulator.prd import _measured_ids, feature_user
from pipeline.measure import MEASURED_ATTRIBUTES, measure_image

ROOT = Path(__file__).resolve().parents[2]
LEVELS: tuple[float, ...] = (0.0, 0.25, 0.5, 0.75, 1.0)
PAGES: tuple[str, ...] = ("landing", "dashboard", "article")
THR = 1.2
HIGH, LOW = 0.8, 0.2
SKIP_RULES = ("app.web.motion", "app.web.type.display")  # 화면에 안 보이거나(움직임) 글꼴을 못 받음

NOISE = (
    "url(\"data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='160' height='160'>"
    "<filter id='n'><feTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='2'/>"
    "<feColorMatrix values='0 0 0 0 0.2 0 0 0 0 0.18 0 0 0 0 0.15 0 0 0 0.35 0'/></filter>"
    "<rect width='100%' height='100%' filter='url(%23n)'/></svg>\")"
)
HUES = ("#c8442f", "#2f6fc8", "#3c9a5f")


# ---- 화면 ----------------------------------------------------------------------
def tokens_for(app: dict[str, Any], inputs: dict[str, float | None]) -> dict[str, Any]:
    """속성 입력(백분위, None=근거 없음) → 토큰 값. 지금 가이드와 같은 evaluate를 쓴다."""
    out: dict[str, Any] = {}
    for rule in app["rules"]:
        vals = [inputs.get(i) for i in rule_inputs(rule)]
        for o in rule_outputs(rule):
            out[o["token"]] = evaluate(o["mapping"], vals)
    return out


def html_page(tok: dict[str, Any], page: str) -> str:
    cols = int(tok["layout.columns"])
    align = tok["layout.align"]
    acc_share = float(tok["color.accent-share"])
    hues = HUES[: max(1, int(round(float(tok["color.accent-hues"]))))]
    shadow = {0: "none", 1: "0 1px 3px rgba(0,0,0,.18)", 2: "0 6px 18px rgba(0,0,0,.22)"}[
        int(round(float(tok["shadow.level"])))
    ]
    bw = float(tok["border.width"])
    bs = float(tok["border.strength"])
    base = float(tok["type.base"])
    scale = float(tok["type.scale"])
    weight = int(tok["font.weight-display"])
    texture = NOISE if tok.get("brief.texture") else "none"
    text_align = "center" if align == "center" else "left"
    n_cards = 6 if page != "dashboard" else 8
    # 강조색 면적 = 첫 화면(960px) 높이 × accent-share 인 맨 위 띠. 배치(열, 간격)와 상관없이 면적이 정해지게
    band_h = int(round(960 * acc_share))
    band = "".join(f"<div style='flex:1;background:{c}'></div>" for c in hues)
    band_html = f"<div style='display:flex;height:{band_h}px;margin:0 -64px 24px'>{band}</div>"
    cards = []
    for i in range(n_cards):
        cards.append(
            f"<div class='card' style='background:#ffffff'><h3>항목 {i + 1}</h3>"
            "<p>짧은 설명 문장이 두 줄 정도 들어가는 카드입니다. 숫자 128과 기호가 섞입니다.</p></div>"
        )
    grid_cols = f"repeat({cols}, 1fr)"
    if align == "asymmetric-grid" and cols > 1:
        grid_cols = "2fr " + " ".join(["1fr"] * (cols - 1))
    para = (
        "<p class='body'>정해진 토큰만 바꾼 연구용 화면입니다. 같은 내용과 같은 색 체계에서 간격, 열, 글자 크기, "
        "모서리, 테두리, 그림자, 강조색 비율만 달라집니다. 이 문단은 한 줄 길이가 얼마나 되는지 보이도록 충분히 "
        "길게 씁니다. 사람들은 대개 한 줄이 너무 길면 읽기 어렵다고 느낍니다.</p>"
    )
    if page == "landing":
        body = (
            f"<section class='hero'><h1>조용한 도구를 위한 작업 공간</h1>{para}"
            "<a class='btn'>시작하기</a></section>"
            f"<section><h2>무엇을 하나요</h2><div class='grid'>{''.join(cards)}</div></section>"
        )
    elif page == "dashboard":
        body = (
            "<section><h1>이번 주 현황</h1></section>"
            f"<section><div class='grid'>{''.join(cards)}</div></section>"
            f"<section><h2>메모</h2>{para}</section>"
        )
    else:
        body = (
            f"<section><h1>긴 글 제목이 여기에 들어갑니다</h1>{para}{para}</section>"
            f"<section><h2>관련 글</h2><div class='grid'>{''.join(cards[:3])}</div></section>"
        )
    return f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><style>
*{{box-sizing:border-box;margin:0}}
body>div:first-child{{margin-top:-{tok["space.section"] / 2}px}}
body{{font-family:sans-serif;background:#f6f3ee {texture};color:#1d1b18;font-size:{base}px;
  line-height:1.5;padding:{tok["space.section"] / 2}px 64px;text-align:{text_align}}}
section{{margin-bottom:{tok["space.section"]}px}}
h1{{font-size:{base * scale**3:.1f}px;font-weight:{weight};line-height:1.15;margin-bottom:16px}}
h2{{font-size:{base * scale**2:.1f}px;font-weight:{weight};margin-bottom:12px}}
h3{{font-size:{base * scale:.1f}px;font-weight:{weight};margin-bottom:8px}}
.body{{max-width:{tok["layout.measure"]}ch;{"margin:0 auto 16px" if align == "center" else "margin-bottom:16px"}}}
.grid{{display:grid;grid-template-columns:{grid_cols};gap:{tok["space.gap"]}px}}
.card{{padding:20px;border-radius:{tok["radius.base"]}px;border:{bw}px solid rgba(29,27,24,{bs});
  box-shadow:{shadow}}}
.btn{{display:inline-block;padding:12px 24px;border-radius:{tok["radius.base"]}px;background:{hues[0]};
  color:#fff;font-weight:{weight}}}
</style></head><body>{band_html}{body}</body></html>"""


def render(htmls: dict[str, str], out_dir: Path) -> None:
    """이름 → HTML 을 PNG로 (Playwright, 1280×960 화면을 960×720으로 줄여 KB 이미지 크기에 맞춤)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    src = out_dir / "_html"
    src.mkdir(exist_ok=True)
    for name, h in htmls.items():
        (src / f"{name}.html").write_text(h, encoding="utf-8")
    script = """
const { chromium } = require('playwright');
const fs = require('fs'); const path = require('path');
(async () => {
  const [src, out] = process.argv.slice(2);
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1280, height: 960 }, deviceScaleFactor: 1 });
  for (const f of fs.readdirSync(src).filter(x => x.endsWith('.html'))) {
    await p.goto('file://' + path.join(src, f));
    await p.screenshot({ path: path.join(out, f.replace('.html', '.png')) });
  }
  await b.close();
})();
"""
    js = out_dir / "_render.js"
    js.write_text(script, encoding="utf-8")
    subprocess.run(["node", str(js), str(src), str(out_dir)], check=True, cwd=str(out_dir))


def measure_png(path: Path) -> dict[str, float]:
    im = Image.open(path).convert("RGB").resize((960, 720), Image.Resampling.LANCZOS)
    return measure_image(im).values


def _measure_all(
    raw_kb: NDArray[np.float64], d: Path, names: list[str], workers: int
) -> dict[str, dict[str, float]]:
    with ProcessPoolExecutor(max_workers=workers) as ex:
        vals = list(ex.map(measure_png, [d / f"{n}.png" for n in names], chunksize=8))
    return {n: to_pct(raw_kb, v) for n, v in zip(names, vals, strict=True)}


# ---- KB 백분위로 옮기기 -----------------------------------------------------------
def _measure_ref(args: tuple[str, str]) -> list[float]:
    img_dir, rid = args
    v = measure_image(Image.open(Path(img_dir) / f"{image_key(rid)}_960.webp")).values
    return [v[a] for a in MEASURED_ATTRIBUTES]


def kb_raw(release: Release, img_dir: str, workers: int, cache: Path) -> NDArray[np.float64]:
    if cache.exists():
        return np.load(cache)
    jobs = [(img_dir, r.id) for r in release.references]
    with ProcessPoolExecutor(max_workers=workers) as ex:
        raw = np.array(list(ex.map(_measure_ref, jobs, chunksize=16)), dtype=np.float64)
    np.save(cache, raw)
    return raw


def to_pct(raw_kb: NDArray[np.float64], v: dict[str, float]) -> dict[str, float]:
    """KB 이미지 사이에서의 백분위 ((아래 개수 + 같음/2) / n), KB 열과 같은 정의."""
    out = {}
    for j, a in enumerate(MEASURED_ATTRIBUTES):
        col = raw_kb[:, j]
        out[a] = float((np.sum(col < v[a]) + 0.5 * np.sum(col == v[a])) / len(col))
    return out


def z_of(release: Release, a: str, pct: float) -> float:
    """사용자 효용과 같은 척도: (백분위 − 0.5) / KB 열 표준편차."""
    v = release.attributes[:, release.attribute_column[a]].astype(np.float64) - 0.5
    v = np.nan_to_num(v, nan=0.0)
    return float((pct - 0.5) / (v.std() + 1e-12))


# ---- 1부: 규칙이 맞나 -------------------------------------------------------------
def part1(release: Release, raw_kb: NDArray[np.float64], work: Path, workers: int) -> dict[str, Any]:
    app = release.applications_web
    neutral: dict[str, float | None] = {}
    htmls: dict[str, str] = {}
    rules = [r for r in app["rules"] if r["id"] not in SKIP_RULES]
    # 입력 속성 하나를 0→1로: 그 속성을 입력으로 쓰는 규칙(토큰)이 함께 움직인다 (가이드와 같은 방식)
    inputs = sorted({i for r in rules for i in rule_inputs(r)})
    for page in PAGES:
        htmls[f"neutral__{page}"] = html_page(tokens_for(app, neutral), page)
        for a_in in inputs:
            for lv in LEVELS:
                htmls[f"{a_in}__{page}__{lv}"] = html_page(tokens_for(app, {a_in: lv}), page)
    render(htmls, work / "p1")
    pct = _measure_all(raw_kb, work / "p1", list(htmls), workers)
    out: dict[str, Any] = {}
    for a_in in inputs:
        target = [a_in] if a_in in MEASURED_ATTRIBUTES else []
        e: dict[str, Any] = {"rules": [r["id"] for r in rules if a_in in rule_inputs(r)], "pages": {}}
        for page in PAGES:
            seq = [pct[f"{a_in}__{page}__{lv}"] for lv in LEVELS]
            pe: dict[str, Any] = {}
            for a in MEASURED_ATTRIBUTES:
                ys = [s[a] for s in seq]
                d = ys[-1] - ys[0]
                if a in target or abs(d) >= 0.1:
                    pe[a] = {"rho": round(spearman(np.array(LEVELS), np.array(ys)), 3), "delta": round(d, 3)}
            e["pages"][page] = pe
        for a in target:
            ds = [e["pages"][p][a]["delta"] for p in PAGES]
            rs = [e["pages"][p][a]["rho"] for p in PAGES]
            e[f"{a}.verdict"] = (
                "correct"
                if all(d > 0.02 for d in ds) and all(r > 0.5 for r in rs)
                else ("wrong" if all(d < -0.02 for d in ds) else "weak_or_mixed")
            )
        out[a_in] = e
    out["_neutral_pct"] = {p: pct[f"neutral__{p}"] for p in PAGES}
    return out


# ---- 2부: 적용한 디자인이 맞나 -------------------------------------------------------
def session_designs(path: str, seed: int) -> dict[str, Any] | None:
    """가상 사용자 하나의 세션과 디자인 입력 세 가지 (모델 이유, 정답 이유, 지금 가이드 경로)."""
    release = _release(path)
    config = DEFAULT_CONFIG
    pu = feature_user(release, seed)
    res = run_session(release, pu.user, config, policy="engine", max_ratings=30, seed=seed, track_found=False)
    space = feature_space(release)
    h = fit_hypotheses(release, res.responses, config, space, image_var=0.5)
    meas = set(_measured_ids(release))
    model_in: dict[str, float | None] = {}
    claims = []
    for n, p, z in h.ranked():
        if abs(z) >= THR and n.startswith("attr."):
            model_in[n] = HIGH if p == "high" else LOW
            claims.append((n, p))
    oracle_in: dict[str, float | None] = {n: (HIGH if p == "high" else LOW) for n, p in pu.truth}
    a = analyze(release, res.responses, config)
    guide_in: dict[str, float | None] = {}
    if a.like_groups:
        g = max(a.like_groups, key=lambda x: sum(x.weights))
        # 지금 가이드 경로: 가장 큰 좋아요 군집의 가중 평균 백분위 중 쓰임(used) 표시된 것만 규칙 입력으로
        sig = signals(release, list(g.rows), list(g.weights), config)
        guide_in = {k: s.mean for k, s in sig.items() if s.used}
    t = set(pu.truth)
    return {
        "seed": seed,
        "truth": pu.truth,
        "claims": claims,
        "tp": len(set(claims) & t),
        "fp": len(set(claims) - t),
        "model_in": model_in,
        "oracle_in": oracle_in,
        "guide_in": guide_in,
        "measured_truth": all(n in meas for n, _ in pu.truth),
    }


def _utility(release: Release, truth: list[list[str]], pct: dict[str, float]) -> float:
    return float(sum((1.0 if p == "high" else -1.0) * z_of(release, n, pct[n]) for n, p in truth if n in pct))


def part2(
    release: Release, raw_kb: NDArray[np.float64], work: Path, path: str, users: int, workers: int
) -> Any:
    app = release.applications_web
    with ProcessPoolExecutor(max_workers=workers) as ex:
        sess = [s for s in ex.map(session_designs, [path] * users, range(users)) if s is not None]
    htmls = {"neutral": html_page(tokens_for(app, {}), "landing")}
    for s in sess:
        for m in ("model", "oracle", "guide"):
            htmls[f"{m}__{s['seed']}"] = html_page(tokens_for(app, s[f"{m}_in"]), "landing")
    render(htmls, work / "p2")
    pct = _measure_all(raw_kb, work / "p2", list(htmls), workers)
    ruled = {i for r in app["rules"] if r["id"] not in SKIP_RULES for i in rule_inputs(r)}
    rows = []
    u0_cache = pct["neutral"]
    for s in sess:
        row: dict[str, Any] = {k: s[k] for k in ("seed", "truth", "claims", "tp", "fp")}
        row["truth_has_rule"] = [n in ruled for n, _ in s["truth"]]
        u0 = _utility(release, s["truth"], u0_cache)
        for m in ("model", "oracle", "guide"):
            row[f"{m}.du"] = _utility(release, s["truth"], pct[f"{m}__{s['seed']}"]) - u0
            row[f"{m}.changed"] = bool(s[f"{m}_in"])
        rows.append(row)
    return rows


def summarize2(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rng = np.random.default_rng(0)
    out: dict[str, Any] = {"n": len(rows)}
    for m in ("model", "oracle", "guide"):
        du = np.array([r[f"{m}.du"] for r in rows])
        ch = np.array([r[f"{m}.changed"] for r in rows])
        out[m] = {
            "changed": round(float(ch.mean()), 3),
            "better": round(float(np.mean(du > 0.05)), 3),
            "worse": round(float(np.mean(du < -0.05)), 3),
            "mean_du": round(float(du.mean()), 3),
        }
    out["model_vs_guide"] = paired_ci([r["model.du"] for r in rows], [r["guide.du"] for r in rows], rng)
    out["oracle_vs_model"] = paired_ci([r["oracle.du"] for r in rows], [r["model.du"] for r in rows], rng)
    with_fp = [r for r in rows if r["fp"] > 0]
    out["model_with_wrong_reason"] = {
        "n": len(with_fp),
        "worse": round(float(np.mean([r["model.du"] < -0.05 for r in with_fp])), 3) if with_fp else None,
    }
    cov = [any(r["truth_has_rule"]) for r in rows]
    out["truth_with_rule_share"] = round(float(np.mean(cov)), 3)
    out["reason_tp_mean"] = round(float(np.mean([r["tp"] for r in rows])), 3)
    out["reason_fp_mean"] = round(float(np.mean([r["fp"] for r in rows])), 3)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m eval.simulator.design_transfer")
    ap.add_argument("release")
    ap.add_argument("--images", required=True)
    ap.add_argument("--users", type=int, default=120)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    t0 = time.time()
    release = _release(args.release)
    raw = kb_raw(release, args.images, args.workers, Path(tempfile.gettempdir()) / "kb_raw_measured.npy")
    check = {
        a: round(spearman(raw[:, j], release.attributes[:, release.attribute_column[a]]), 3)
        for j, a in enumerate(MEASURED_ATTRIBUTES)
    }
    work = Path(tempfile.mkdtemp(prefix="egt_s_"))
    p1 = part1(release, raw, work, args.workers)
    rows = part2(release, raw, work, args.release, args.users, args.workers)
    report = {
        "date": dt.date.today().isoformat(),
        "experiment": "S",
        "release": args.release,
        "measure_check_spearman": check,
        "part1": p1,
        "part2": summarize2(rows),
        "rows": rows,
        "renders": str(work),
        "seconds": round(time.time() - t0, 1),
    }
    out = Path(args.out or ROOT / f"eval/reports/prd-S-{report['date']}.json")
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{report['seconds']}초 → {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
