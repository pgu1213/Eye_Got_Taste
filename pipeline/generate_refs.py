"""키워드만으로 만든 추상 시각요소 레퍼런스 이미지 생성기.

Codex CLI(ChatGPT 구독 로그인)의 이미지 생성 도구를 한 장씩 호출한다.
프롬프트는 키워드를 쉼표로 이은 문자열 그대로이고, 그 키워드가 곧 이미지의 라벨이 된다.
비교 화면에 쓰려고 1~2개 키워드만 바꾼 근접 쌍(base, variant)을 연달아 만든다.

사용법:
    python -m pipeline.generate_refs plan            # 계획 파일 생성(이미 있으면 유지)
    python -m pipeline.generate_refs run             # 계획 순서대로 생성, 사용 한도에 닿으면 멈춤
    python -m pipeline.generate_refs pairs           # 완성된 쌍 목록만 다시 계산

이미지, 계획, manifest 는 생성 중에는 data/generated/refs/ (git 제외)에 두고,
export 명령으로 data/manifests/ 에 복사해 커밋한다. 모든 기록에는 ai_generated 표시가 붙고,
split 명령으로 AI 생성분만 다른 폴더로 분리할 수 있다.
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

# 저장소 위치. 스크립트를 저장소 밖(또는 git 제외 폴더)으로 복사해 돌릴 때는 REFS_ROOT 로 지정한다.
ROOT = Path(os.environ.get("REFS_ROOT", Path(__file__).resolve().parents[1]))
# 생성 중 상태는 git 제외 폴더에 둔다. 작업 폴더의 브랜치를 바꿔도 진행 상황이 사라지지 않는다.
STATE_DIR = ROOT / "data" / "generated" / "refs"
PLAN_PATH = STATE_DIR / "plan.json"
IMAGES_JSONL = STATE_DIR / "images.jsonl"
PAIRS_PATH = STATE_DIR / "pairs.json"
# 커밋용 사본 위치 (export 명령이 복사한다)
MANIFEST_DIR = ROOT / "data" / "manifests"
EXPORT_NAMES = {
    PLAN_PATH: "generated_refs_plan.json",
    IMAGES_JSONL: "generated_refs.jsonl",
    PAIRS_PATH: "generated_refs_pairs.json",
}
AI_DIR_DEFAULT = ROOT / "data" / "generated" / "ai_only"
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

# 공간 장르는 실제 사진처럼 보이게 한다. 표현 방식도 사진 계열만 쓴다.
SPACE_GENRES = {"architecture", "interior", "urban", "nature", "light_shadow"}
REAL_RENDERING = ["photographic", "film grain analog"]
SPACE_SUFFIX = "realistic photograph, real-world detail"

AXIS_ORDER = ["subject", "form", "material", "light", "palette", "composition", "rendering", "mood"]
# 쌍에서 바꿀 축. subject 는 바꾸지 않아야 시각요소 차이만 남는다.
VARIABLE_AXES = ["form", "material", "light", "palette", "composition", "rendering", "mood"]

GEN_INSTRUCTION = (
    "Call your image generation tool exactly once. Use this prompt verbatim, "
    "do not add, expand or rewrite any words: \"{prompt}\". "
    "Do not run any shell commands. After the image is generated, reply only with DONE."
)

QA_INSTRUCTION = (
    "Look at the local image {path} with your image viewing tool. Judge whether it shows strong "
    "AI-generated tells: garbled or fake text and logos, warped or impossible geometry, melted, merged "
    "or duplicated objects, waxy plastic surfaces where a real material is expected, excessive glow, "
    "bloom or oversaturation, an overly smooth CG look in a scene meant to be photographic, uncanny "
    "faces or hands, or recognizable copyrighted characters, logos or game assets. "
    "If there is at least one strong tell, call your image generation tool exactly once to edit {path} "
    "(pass its absolute path in referenced_image_paths) with a prompt that starts with "
    "\"Edit this image. Fix: \", lists the concrete fixes, and ends with "
    "\"Keep the subject, composition, palette and style the same.\"{realism} "
    "If there is no strong tell, do not generate anything. Do not run any shell commands. "
    "Finally reply with exactly one line of JSON: {{\"issues\": [short strings], \"fixed\": true or false}}."
)
QA_REALISM = (
    " This is meant to look like a real photograph of a real place, so also fix anything that makes it "
    "look rendered or artificial."
)

EDIT_INSTRUCTION = (
    "Call your image generation tool exactly once to edit the local image {path} "
    "(pass its absolute path in referenced_image_paths). Use this prompt verbatim, do not add, expand "
    "or rewrite any words: \"{prompt}\". Do not run any shell commands. "
    "After the image is generated, reply only with DONE."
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


def gen_prompt(keywords: dict[str, str], genre: str) -> str:
    """도구에 실제로 보내는 프롬프트. 키워드 뒤에 라벨이 아닌 고정 문구를 붙인다."""
    parts = [to_prompt(keywords)]
    if genre in SPACE_GENRES:
        parts.append(SPACE_SUFFIX)
    parts.append(FORMAT_SUFFIX)
    return ", ".join(parts)


def edit_prompt(base: dict[str, str], variant: dict[str, str], axes: list[str]) -> str:
    changes = "; ".join(f"{base[a]} -> {variant[a]}" for a in axes)
    keep = "the subject and every other detail" if "composition" in axes else (
        "the subject, camera angle, composition and every other detail")
    return f"Edit this image. Change only: {changes}. Keep {keep} the same."


# ------------------------------------------------------------------
# 계획
# ------------------------------------------------------------------
def build_plan(n_groups: int, seed: int) -> dict:
    """키워드 몇 개만 무작위로 뽑는다.

    장르 주제는 약 70% 확률로 넣고, 시각 축은 7개 중 3~4개만 고른다.
    variant 는 고른 시각 축 중 1~2개의 값만 바꾸고, base 이미지를 편집해서 만든다.
    공간 장르는 표현 방식을 사진 계열로만 고른다.
    """
    rng = random.Random(seed)
    genres = list(SUBJECTS)
    groups = []
    seen: set[str] = set()
    gi = 0

    def pool(axis: str, genre: str) -> list[str]:
        if axis == "rendering" and genre in SPACE_GENRES:
            return REAL_RENDERING
        return AXES[axis]

    while len(groups) < n_groups:
        genre = genres[gi % len(genres)]  # 장르를 돌아가며 고르게 섞는다
        gi += 1
        base: dict[str, str] = {}
        if rng.random() < 0.7:
            base["subject"] = rng.choice(SUBJECTS[genre])
        else:
            genre = "abstract"
        for axis in rng.sample(VARIABLE_AXES, rng.choice([3, 4])):
            base[axis] = rng.choice(pool(axis, genre))
        prompt = to_prompt(base)
        if prompt in seen:
            continue
        chosen = [a for a in VARIABLE_AXES if a in base and len(pool(a, genre)) > 1]
        n_diff = 1 if rng.random() < 0.6 else 2
        diff_axes = rng.sample(chosen, min(n_diff, len(chosen)))
        variant = dict(base)
        for axis in diff_axes:
            variant[axis] = rng.choice([v for v in pool(axis, genre) if v != base[axis]])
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
        "version": 3,
        "created_at": now(),
        "seed": seed,
        "model": CODEX_MODEL,
        "pair_method": "variant = edit of QA-checked base",
        "space_genres": sorted(SPACE_GENRES),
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

    pat = re.compile(r"imagegen\(\s*\{[^}]*?prompt\s*:\s*(\"(?:[^\"\\]|\\.)*\")", re.S)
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
                try:
                    return json.loads(m.group(1))
                except json.JSONDecodeError:
                    return m.group(1)
    return None


def call_codex(instruction: str) -> dict:
    """Codex 를 한 번 실행하고 새로 생긴 이미지와 마지막 답을 돌려준다."""
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    cmd = [
        CODEX_EXE, "exec", "--skip-git-repo-check", "-s", "read-only", "-m", CODEX_MODEL,
        "-c", 'model_reasoning_effort="low"', "--json", instruction,
    ]
    t0 = time.time()
    try:
        proc = subprocess.run(
            cmd, cwd=WORK_DIR, capture_output=True, stdin=subprocess.DEVNULL, text=True,
            encoding="utf-8", errors="replace", timeout=600,
        )
        out, err = proc.stdout, proc.stderr
    except subprocess.TimeoutExpired as e:
        return {"ok": False, "reason": "timeout", "detail": str(e)[:500], "pngs": [], "last": ""}
    elapsed = round(time.time() - t0, 1)

    thread_id = None
    messages: list[str] = []
    last = ""
    for line in out.splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "thread.started":
            thread_id = ev.get("thread_id")
        if ev.get("type") in ("turn.failed", "error"):
            messages.append(json.dumps(ev, ensure_ascii=False)[:500])
        item = ev.get("item") or {}
        if item.get("type") == "agent_message":
            last = item.get("text", "")
            messages.append(last)
        elif item.get("type") == "error":
            msg = item.get("message", "")
            if "unrecognized configuration" not in msg and "Code Mode" not in msg:
                messages.append(msg)

    pngs: list[Path] = []
    if thread_id:
        gdir = CODEX_HOME / "generated_images" / thread_id
        if gdir.exists():
            pngs = sorted(gdir.glob("*.png"), key=lambda p: p.stat().st_mtime)
    text = " | ".join(messages)
    low = (text + " " + err[-2000:]).lower()
    is_limit = any(m in low for m in LIMIT_MARKERS)
    actual = None
    if pngs and thread_id:
        rollout = find_rollout(thread_id)
        if rollout:
            actual = prompt_from_rollout(rollout)
    return {
        "ok": proc.returncode == 0 and not (is_limit and not pngs),
        "reason": "limit" if is_limit and not pngs else ("" if proc.returncode == 0 else "exit"),
        "detail": text[:800] or err[-800:],
        "thread_id": thread_id,
        "elapsed_s": elapsed,
        "pngs": pngs,
        "last": last,
        "actual_prompt": actual,
    }


def parse_qa(text: str) -> dict:
    import re

    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return {"issues": [], "fixed": None, "raw": text[:300]}
    try:
        d = json.loads(m.group(0))
        return {"issues": list(d.get("issues") or []), "fixed": bool(d.get("fixed"))}
    except (json.JSONDecodeError, AttributeError):
        return {"issues": [], "fixed": None, "raw": text[:300]}


def ai_mark(rec: dict) -> dict:
    """AI 생성 자료 표시. 나중에 AI 생성분만 골라내거나 빼낼 때 이 값을 본다."""
    steps = ["generate"] if rec.get("role") == "base" else ["edit_of_base"]
    if (rec.get("qa") or {}).get("fixed"):
        steps.append("ai_fix")
    return {
        "ai_generated": True,
        "provenance": {
            "kind": "ai_generated",
            "generator": "OpenAI image_gen via Codex CLI",
            "model": CODEX_MODEL,
            "steps": steps,
            "license_note": "AI 생성 이미지. 박물관, 공용 라이선스 수집 이미지와 섞지 말고 이 표시로 구분한다.",
        },
    }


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
class Stop(Exception):
    pass


class Runner:
    def __init__(self, min_gap: float, max_gap: float, max_images: int | None, qa: bool):
        self.min_gap, self.max_gap, self.max_images, self.qa = min_gap, max_gap, max_images, qa
        self.made = 0
        self.fails = 0

    def rest(self, factor: float = 1.0) -> None:
        time.sleep(random.uniform(self.min_gap, self.max_gap) * factor)

    def check(self, res: dict, what: str) -> bool:
        if res["ok"]:
            self.fails = 0
            return True
        self.fails += 1
        log(f"{what} 실패({res['reason'] or 'error'}): {res.get('detail', '')[:300]}")
        if res["reason"] == "limit" or self.fails >= 3:
            raise Stop("사용 한도 또는 연속 실패")
        self.rest(2)
        return False

    def save(self, rec: dict, src: Path, dest: Path) -> None:
        shutil.copy2(src, dest)
        w, h = png_size(dest)
        rec.update(ai_mark(rec))
        rec.update({
            "file": f"data/generated/refs/images/{dest.name}",
            "width": w, "height": h, "bytes": dest.stat().st_size, "sha256": sha256(dest),
            "source": "codex-cli image_gen (ChatGPT subscription)",
            "codex_model": CODEX_MODEL,
            "created_at": now(),
        })
        with IMAGES_JSONL.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self.made += 1

    def make_base(self, g: dict, img: dict) -> bool:
        prompt = gen_prompt(img["keywords"], g["genre"])
        res = call_codex(GEN_INSTRUCTION.format(prompt=prompt))
        if not self.check(res, img["id"]) or not res["pngs"]:
            if res["ok"] and not res["pngs"]:
                log(f"{img['id']} 이미지 없음: {res['detail'][:200]}")
            return False
        raw = IMAGE_DIR / f"{img['id']}_raw.png"
        shutil.copy2(res["pngs"][-1], raw)
        rec = {
            "id": img["id"], "group_id": g["group_id"], "role": "base",
            "pair_with": f"{g['group_id']}b", "genre": g["genre"], "diff_axes": g["diff_axes"],
            "keywords": img["keywords"],
            "labels": [img["keywords"][a] for a in AXIS_ORDER if a in img["keywords"]],
            "prompt": prompt, "actual_prompt": res["actual_prompt"],
            "prompt_verbatim": res["actual_prompt"] == prompt,
            "codex_thread_id": res["thread_id"], "elapsed_s": res["elapsed_s"],
            "raw_file": f"data/generated/refs/images/{raw.name}",
            "qa": None,
        }
        final = raw
        log(f"{img['id']} 생성 ({res['elapsed_s']}s, verbatim={rec['prompt_verbatim']}) {prompt}")
        if self.qa:
            self.rest(0.4)
            realism = QA_REALISM if g["genre"] in SPACE_GENRES else ""
            q = call_codex(QA_INSTRUCTION.format(path=str(raw), realism=realism))
            if self.check(q, f"{img['id']} 점검"):
                qa = parse_qa(q["last"])
                qa["fix_prompt"] = q["actual_prompt"]
                qa["codex_thread_id"] = q["thread_id"]
                if q["pngs"]:
                    final = q["pngs"][-1]
                    qa["fixed"] = True
                rec["qa"] = qa
                log(f"{img['id']} 점검: 보정={qa.get('fixed')} 문제={qa.get('issues')}")
        self.save(rec, final, IMAGE_DIR / f"{img['id']}.png")
        return True

    def make_variant(self, g: dict, base_img: dict, img: dict, base_rec: dict) -> bool:
        base_path = ROOT / base_rec["file"]
        prompt = edit_prompt(base_img["keywords"], img["keywords"], g["diff_axes"])
        res = call_codex(EDIT_INSTRUCTION.format(path=str(base_path), prompt=prompt))
        if not self.check(res, img["id"]) or not res["pngs"]:
            if res["ok"] and not res["pngs"]:
                log(f"{img['id']} 이미지 없음: {res['detail'][:200]}")
            return False
        rec = {
            "id": img["id"], "group_id": g["group_id"], "role": "variant",
            "pair_with": base_img["id"], "genre": g["genre"], "diff_axes": g["diff_axes"],
            "keywords": img["keywords"],
            "labels": [img["keywords"][a] for a in AXIS_ORDER if a in img["keywords"]],
            "made_by": "edit_of_base",
            "prompt": prompt, "actual_prompt": res["actual_prompt"],
            "prompt_verbatim": res["actual_prompt"] == prompt,
            "codex_thread_id": res["thread_id"], "elapsed_s": res["elapsed_s"],
        }
        self.save(rec, res["pngs"][-1], IMAGE_DIR / f"{img['id']}.png")
        log(f"{img['id']} 편집 ({res['elapsed_s']}s) {prompt}")
        return True

    def run(self) -> None:
        plan = load_plan()
        done = load_done()
        IMAGE_DIR.mkdir(parents=True, exist_ok=True)
        log(f"시작: 계획 {len(plan['groups'])}쌍, 이미 생성 {len(done)}장, 점검={self.qa}")
        try:
            for g in plan["groups"]:
                a, b = g["images"]
                if a["id"] in done and b["id"] in done:
                    continue
                if self.max_images is not None and self.made >= self.max_images:
                    log(f"지정한 장수 {self.max_images}장에 도달해 멈춤")
                    break
                if a["id"] not in done:
                    if not self.make_base(g, a):
                        continue
                    done = load_done()
                    self.rest(0.5)
                if self.make_variant(g, a, b, done[a["id"]]):
                    done = load_done()
                write_pairs()
                self.rest()
            else:
                log("계획을 모두 마침")
        except Stop as e:
            log(f"{e}로 멈춤")
            write_pairs()
            sys.exit(3)
        write_pairs()


def mark_all() -> int:
    if not IMAGES_JSONL.exists():
        return 0
    recs = [json.loads(l) for l in IMAGES_JSONL.read_text(encoding="utf-8").splitlines() if l.strip()]
    for r in recs:
        r.update(ai_mark(r))
    IMAGES_JSONL.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs), encoding="utf-8")
    return len(recs)


def split_ai(out: Path, move: bool, with_raw: bool) -> int:
    """ai_generated 표시가 있는 이미지와 기록만 out 폴더로 분리한다."""
    (out / "images").mkdir(parents=True, exist_ok=True)
    recs = [json.loads(l) for l in IMAGES_JSONL.read_text(encoding="utf-8").splitlines() if l.strip()]
    ai = [r for r in recs if r.get("ai_generated")]
    op = shutil.move if move else shutil.copy2
    for r in ai:
        files = [r["file"]] + ([r["raw_file"]] if with_raw and r.get("raw_file") else [])
        for f in files:
            src = ROOT / f
            if src.exists():
                op(str(src), str(out / "images" / src.name))
    (out / "images.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in ai), encoding="utf-8")
    if move:
        rest = [r for r in recs if not r.get("ai_generated")]
        IMAGES_JSONL.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rest), encoding="utf-8")
    return len(ai)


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
    r.add_argument("--no-qa", action="store_true")
    sub.add_parser("pairs")
    sub.add_parser("mark", help="기존 기록에 AI 생성 표시를 채운다")
    sp = sub.add_parser("split", help="AI 생성 이미지와 기록만 다른 폴더로 분리한다")
    sp.add_argument("--out", default=str(AI_DIR_DEFAULT))
    sp.add_argument("--move", action="store_true", help="복사 대신 옮긴다")
    sp.add_argument("--with-raw", action="store_true", help="보정 전 원본도 함께")
    sub.add_parser("export", help="상태 파일을 data/manifests 로 복사한다(커밋용)")
    args = ap.parse_args()

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    if args.cmd == "plan":
        if PLAN_PATH.exists() and not args.force:
            print(f"계획 파일이 이미 있음: {PLAN_PATH}")
            return
        plan = build_plan(args.groups, args.seed)
        PLAN_PATH.write_text(json.dumps(plan, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"계획 {len(plan['groups'])}쌍 저장: {PLAN_PATH}")
    elif args.cmd == "run":
        Runner(args.min_gap, args.max_gap, args.max_images, not args.no_qa).run()
    elif args.cmd == "pairs":
        print(f"완성 쌍 {write_pairs()}개")
    elif args.cmd == "mark":
        print(f"표시한 기록 {mark_all()}개")
    elif args.cmd == "split":
        n = split_ai(Path(args.out), args.move, args.with_raw)
        print(f"AI 생성 이미지 {n}장을 {args.out} 로 {'옮김' if args.move else '복사함'}")
    elif args.cmd == "export":
        MANIFEST_DIR.mkdir(parents=True, exist_ok=True)
        for src, name in EXPORT_NAMES.items():
            if src.exists():
                shutil.copy2(src, MANIFEST_DIR / name)
        print(f"{MANIFEST_DIR} 로 복사함")


if __name__ == "__main__":
    main()
