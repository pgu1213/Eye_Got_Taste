"""키워드만으로 만든 추상 시각요소 레퍼런스 이미지 생성기.

Codex CLI(ChatGPT 구독 로그인)의 이미지 생성 도구를 한 장씩 호출한다.
프롬프트는 키워드를 쉼표로 이은 문자열 그대로이고, 그 키워드가 곧 이미지의 라벨이 된다.
비교 화면에 쓰려고 1~2개 키워드만 바꾼 근접 쌍(base, variant)을 연달아 만든다.

사용법:
    python -m pipeline.generate_refs plan            # 계획 파일 생성(이미 있으면 유지)
    python -m pipeline.generate_refs run             # 계획 순서대로 생성, 사용 한도에 닿으면 멈춤
    python -m pipeline.generate_refs pairs           # 완성된 쌍 목록만 다시 계산

이미지 원본은 data/generated/refs/images/ (git 제외),
계획과 manifest는 data/manifests/ 에 저장한다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_DIR = ROOT / "data" / "manifests"
PLAN_PATH = MANIFEST_DIR / "generated_refs_plan.json"
IMAGES_JSONL = MANIFEST_DIR / "generated_refs.jsonl"
PAIRS_PATH = MANIFEST_DIR / "generated_refs_pairs.json"
IMAGE_DIR = ROOT / "data" / "generated" / "refs" / "images"
WORK_DIR = ROOT / "data" / "generated" / "refs" / "_work"
LOG_PATH = ROOT / "data" / "generated" / "refs" / "run.log"

CODEX_HOME = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
# 베르니 요청: Codex 쪽 모델은 Luna 6 을 쓴다.
CODEX_MODEL = os.environ.get("CODEX_MODEL", "gpt-6-luna")
CODEX_EXE = os.environ.get(
    "CODEX_EXE",
    r"C:\Program Files\WindowsApps\OpenAI.Codex_26.1201.5006.0_x64__2p2nqsd0c76g0\app\resources\codex.exe",
)

# ------------------------------------------------------------------
# 키워드 풀
# subject 는 장르(genre)와 함께 고르고, 나머지 축은 시각요소만 담는다.
# ------------------------------------------------------------------
SUBJECTS: dict[str, list[str]] = {
    "architecture": [
        "brutalist building facade", "spiral staircase", "colonnade corridor",
        "glass atrium", "modernist pavilion", "arched courtyard", "concrete bridge underside",
    ],
    "interior": [
        "minimal living room", "cafe interior", "library reading room",
        "hotel lobby", "bathroom tiles", "kitchen counter",
    ],
    "game": [
        "fantasy game village", "sci-fi game corridor", "isometric game level",
        "racing game track", "puzzle game board", "game item icons",
        "platformer game stage", "game title screen",
    ],
    "object": [
        "ceramic vase", "wireless headphones", "desk lamp", "sneaker",
        "perfume bottle", "lounge chair", "mechanical keyboard", "teapot", "wristwatch",
    ],
    "poster": [
        "event poster layout", "album cover", "book cover", "magazine spread",
        "festival typography poster", "exhibition poster",
    ],
    "texture": [
        "fabric weave texture", "stone surface", "paper fibers texture",
        "liquid surface ripples", "metal surface", "tree bark texture",
    ],
    "form": [
        "abstract geometric sculpture", "floating spheres", "folded ribbon form",
        "stacked blocks", "organic blob forms", "interlocking rings", "twisted column",
    ],
    "light_shadow": [
        "window light on wall", "shadow pattern through blinds", "light beam in dust",
        "caustic light reflections", "silhouette against light",
    ],
    "nature": [
        "desert dunes", "forest path", "ocean horizon", "mountain ridge",
        "flower close-up", "rice terraces",
    ],
    "urban": [
        "night city street", "rooftop skyline", "subway platform", "parking garage",
    ],
    "product_scene": [
        "plated dessert", "coffee cup still life", "cosmetics packaging",
        "electric car", "bicycle", "garment drape",
    ],
}

AXES: dict[str, list[str]] = {
    "form": [
        "geometric angular", "soft rounded", "organic flowing", "fragmented",
        "modular grid", "layered planes", "radial", "asymmetric balance",
        "thin linear", "heavy monolithic",
    ],
    "material": [
        "raw concrete", "frosted glass", "brushed aluminum", "glossy plastic",
        "matte ceramic", "natural oak wood", "chrome reflective", "velvet fabric",
        "recycled paper", "translucent resin", "terracotta clay", "rough stone",
    ],
    "light": [
        "raking side light", "soft diffused overcast", "strong backlight rim",
        "neon glow", "harsh noon sun", "golden hour warm", "studio softbox",
        "low key dramatic", "volumetric haze", "cool moonlight",
    ],
    "palette": [
        "monochrome warm grey", "pastel candy", "saturated primaries",
        "earthy terracotta", "duotone blue orange", "black and white high contrast",
        "muted sage green", "neon magenta cyan", "desaturated cool blue",
        "sepia vintage", "deep jewel tones", "off-white minimal",
    ],
    "composition": [
        "centered symmetric", "rule of thirds", "dense repeating pattern",
        "vast negative space", "dynamic diagonal", "macro close-up",
        "isometric view", "flat frontal elevation", "low angle", "top-down flat lay",
    ],
    "rendering": [
        "photographic", "3D render", "flat vector illustration", "pixel art",
        "low poly", "paper collage", "risograph print", "film grain analog",
        "watercolor wash", "clay render",
    ],
    "mood": [
        "calm", "energetic", "nostalgic", "futuristic", "playful",
        "austere", "cozy", "mysterious",
    ],
}

# 이미지 도구에 비율 옵션이 없어서 프롬프트 끝에 고정으로 붙인다. 라벨에는 넣지 않는다.
FORMAT_SUFFIX = "square format"

AXIS_ORDER = ["subject", "form", "material", "light", "palette", "composition", "rendering", "mood"]
# 쌍에서 바꿀 축. subject 는 바꾸지 않아야 시각요소 차이만 남는다.
VARIABLE_AXES = ["form", "material", "light", "palette", "composition", "rendering", "mood"]

INSTRUCTION = (
    "Call your image generation tool exactly once. Use this prompt verbatim, "
    "do not add, expand or rewrite any words: \"{prompt}\". Square 1:1 output. "
    "Do not run any shell commands. After the image is generated, reply only with DONE."
)

LIMIT_MARKERS = ("usage limit", "rate limit", "quota", "limit reached", "too many requests", "429", "try again in", "upgrade")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log(msg: str) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    line = f"[{now()}] {msg}"
    print(line, flush=True)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def to_prompt(keywords: dict[str, str]) -> str:
    return ", ".join(keywords[a] for a in AXIS_ORDER if a in keywords)


# ------------------------------------------------------------------
# 계획
# ------------------------------------------------------------------
def build_plan(n_groups: int, seed: int) -> dict:
    """키워드 몇 개만 무작위로 뽑는다.

    장르 주제는 약 70% 확률로 넣고, 시각 축은 7개 중 3~4개만 고른다.
    variant 는 고른 시각 축 중 1~2개의 값만 바꾼다.
    """
    rng = random.Random(seed)
    genres = list(SUBJECTS)
    groups = []
    seen: set[str] = set()
    gi = 0
    while len(groups) < n_groups:
        genre = genres[gi % len(genres)]  # 장르를 돌아가며 고르게 섞는다
        gi += 1
        base: dict[str, str] = {}
        if rng.random() < 0.7:
            base["subject"] = rng.choice(SUBJECTS[genre])
        else:
            genre = "abstract"
        for axis in rng.sample(VARIABLE_AXES, rng.choice([3, 4])):
            base[axis] = rng.choice(AXES[axis])
        prompt = to_prompt(base)
        if prompt in seen:
            continue
        chosen = [a for a in VARIABLE_AXES if a in base]
        n_diff = 1 if rng.random() < 0.6 else 2
        diff_axes = rng.sample(chosen, n_diff)
        variant = dict(base)
        for axis in diff_axes:
            variant[axis] = rng.choice([v for v in AXES[axis] if v != base[axis]])
        seen.add(prompt)
        gid = f"g{len(groups):04d}"
        groups.append({
            "group_id": gid,
            "genre": genre,
            "diff_axes": diff_axes,
            "images": [
                {"id": f"{gid}a", "role": "base", "keywords": base, "prompt": prompt},
                {"id": f"{gid}b", "role": "variant", "keywords": variant, "prompt": to_prompt(variant)},
            ],
        })
    return {
        "version": 2,
        "created_at": now(),
        "seed": seed,
        "model": CODEX_MODEL,
        "axis_order": AXIS_ORDER,
        "subjects": SUBJECTS,
        "axes": AXES,
        "groups": groups,
    }


def load_plan() -> dict:
    return json.loads(PLAN_PATH.read_text(encoding="utf-8"))


def load_done() -> dict[str, dict]:
    done: dict[str, dict] = {}
    if IMAGES_JSONL.exists():
        for line in IMAGES_JSONL.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                done[rec["id"]] = rec
    return done


# ------------------------------------------------------------------
# Codex 호출
# ------------------------------------------------------------------
def find_rollout(thread_id: str) -> Path | None:
    hits = list((CODEX_HOME / "sessions").rglob(f"*{thread_id}.jsonl"))
    return hits[0] if hits else None


def prompt_from_rollout(path: Path) -> str | None:
    """rollout 에서 이미지 도구에 실제로 들어간 prompt 를 꺼낸다."""
    import re

    pat = re.compile(r"image_gen__imagegen\(\{prompt:(\"(?:[^\"\\]|\\.)*\")")
    with path.open(encoding="utf-8") as f:
        for line in f:
            if '"custom_tool_call"' not in line or "imagegen" not in line:
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            inp = d.get("payload", {}).get("input", "")
            m = pat.search(inp)
            if m:
                return json.loads(m.group(1))
    return None


def generate_one(prompt: str) -> dict:
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    cmd = [
        CODEX_EXE, "exec", "--skip-git-repo-check", "-s", "read-only", "-m", CODEX_MODEL,
        "-c", 'model_reasoning_effort="low"', "--json",
        INSTRUCTION.format(prompt=prompt),
    ]
    t0 = time.time()
    try:
        proc = subprocess.run(
            cmd, cwd=WORK_DIR, capture_output=True, stdin=subprocess.DEVNULL, text=True,
            encoding="utf-8", errors="replace", timeout=600,
        )
        out, err = proc.stdout, proc.stderr
    except subprocess.TimeoutExpired as e:
        return {"ok": False, "reason": "timeout", "detail": str(e)[:500]}
    elapsed = round(time.time() - t0, 1)

    thread_id = None
    messages: list[str] = []
    failed = False
    for line in out.splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "thread.started":
            thread_id = ev.get("thread_id")
        if ev.get("type") in ("turn.failed", "error"):
            failed = True
            messages.append(json.dumps(ev, ensure_ascii=False)[:500])
        item = ev.get("item") or {}
        if item.get("type") == "agent_message":
            messages.append(item.get("text", ""))
        elif item.get("type") == "error":
            msg = item.get("message", "")
            if "unrecognized configuration" not in msg:
                messages.append(msg)

    pngs: list[Path] = []
    if thread_id:
        gdir = CODEX_HOME / "generated_images" / thread_id
        if gdir.exists():
            pngs = sorted(gdir.glob("*.png"), key=lambda p: p.stat().st_mtime)
    text = " | ".join(messages)
    low = (text + " " + err[-2000:]).lower()
    if not pngs:
        is_limit = any(m in low for m in LIMIT_MARKERS)
        return {"ok": False, "reason": "limit" if is_limit else "no_image",
                "detail": text[:800] or err[-800:], "thread_id": thread_id, "elapsed_s": elapsed}

    actual = None
    rollout = find_rollout(thread_id)
    if rollout:
        actual = prompt_from_rollout(rollout)
    return {"ok": True, "png": pngs[-1], "thread_id": thread_id,
            "actual_prompt": actual, "elapsed_s": elapsed, "n_images": len(pngs),
            "failed_flag": failed}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def png_size(path: Path) -> tuple[int, int]:
    with path.open("rb") as f:
        head = f.read(24)
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


# ------------------------------------------------------------------
# 쌍 목록
# ------------------------------------------------------------------
def write_pairs() -> int:
    plan = load_plan()
    done = load_done()
    pairs = []
    for g in plan["groups"]:
        a, b = g["images"]
        if a["id"] in done and b["id"] in done:
            pairs.append({
                "id": f"pair:{g['group_id']}",
                "group_id": g["group_id"],
                "genre": g["genre"],
                "a": a["id"],
                "b": b["id"],
                "diff_axes": g["diff_axes"],
                "diff": {ax: {"a": a["keywords"][ax], "b": b["keywords"][ax]} for ax in g["diff_axes"]},
            })
    PAIRS_PATH.write_text(json.dumps(pairs, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return len(pairs)


# ------------------------------------------------------------------
# 실행
# ------------------------------------------------------------------
def run(min_gap: float, max_gap: float, max_images: int | None) -> None:
    plan = load_plan()
    done = load_done()
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    made = 0
    consecutive_fail = 0
    log(f"시작: 계획 {len(plan['groups'])}쌍, 이미 생성 {len(done)}장")
    for g in plan["groups"]:
        skip_group = False
        for img in g["images"]:
            if img["id"] in done:
                continue
            if skip_group:
                break
            if max_images is not None and made >= max_images:
                log(f"지정한 장수 {max_images}장에 도달해 멈춤")
                write_pairs()
                return
            sent_prompt = f"{img['prompt']}, {FORMAT_SUFFIX}"
            res = generate_one(sent_prompt)
            if not res["ok"]:
                consecutive_fail += 1
                log(f"{img['id']} 실패({res['reason']}): {res.get('detail','')[:300]}")
                if res["reason"] == "limit" or consecutive_fail >= 3:
                    log("사용 한도 또는 연속 실패로 멈춤")
                    write_pairs()
                    sys.exit(3)
                skip_group = img["role"] == "base"
                time.sleep(random.uniform(min_gap, max_gap) * 2)
                continue
            consecutive_fail = 0
            dest = IMAGE_DIR / f"{img['id']}.png"
            shutil.copy2(res["png"], dest)
            w, h = png_size(dest)
            rec = {
                "id": img["id"],
                "group_id": g["group_id"],
                "role": img["role"],
                "pair_with": f"{g['group_id']}{'b' if img['role'] == 'base' else 'a'}",
                "genre": g["genre"],
                "diff_axes": g["diff_axes"],
                "keywords": img["keywords"],
                "labels": [img["keywords"][a] for a in AXIS_ORDER if a in img["keywords"]],
                "prompt": sent_prompt,
                "actual_prompt": res["actual_prompt"],
                "prompt_verbatim": res["actual_prompt"] == sent_prompt,
                "file": f"data/generated/refs/images/{dest.name}",
                "width": w,
                "height": h,
                "bytes": dest.stat().st_size,
                "sha256": sha256(dest),
                "source": "codex-cli image_gen (ChatGPT subscription)",
                "codex_model": CODEX_MODEL,
                "codex_thread_id": res["thread_id"],
                "elapsed_s": res["elapsed_s"],
                "created_at": now(),
            }
            with IMAGES_JSONL.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            done[img["id"]] = rec
            made += 1
            log(f"{img['id']} 완료 ({res['elapsed_s']}s, verbatim={rec['prompt_verbatim']}) {sent_prompt}")
            gap = random.uniform(min_gap, max_gap)
            # base 와 variant 사이에는 짧게, 쌍이 끝나면 길게 쉰다.
            time.sleep(gap * (0.5 if img["role"] == "base" else 1.0))
        if not skip_group:
            write_pairs()
    log("계획을 모두 마침")
    write_pairs()


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--groups", type=int, default=600)
    p.add_argument("--seed", type=int, default=20261210)
    p.add_argument("--force", action="store_true")
    r = sub.add_parser("run")
    r.add_argument("--min-gap", type=float, default=40)
    r.add_argument("--max-gap", type=float, default=100)
    r.add_argument("--max-images", type=int, default=None)
    sub.add_parser("pairs")
    args = ap.parse_args()

    MANIFEST_DIR.mkdir(parents=True, exist_ok=True)
    if args.cmd == "plan":
        if PLAN_PATH.exists() and not args.force:
            print(f"계획 파일이 이미 있음: {PLAN_PATH}")
            return
        plan = build_plan(args.groups, args.seed)
        PLAN_PATH.write_text(json.dumps(plan, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"계획 {len(plan['groups'])}쌍 저장: {PLAN_PATH}")
    elif args.cmd == "run":
        run(args.min_gap, args.max_gap, args.max_images)
    elif args.cmd == "pairs":
        print(f"완성 쌍 {write_pairs()}개")


if __name__ == "__main__":
    main()
