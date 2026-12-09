"""계측과 이미지 임베딩 (python -m pipeline embed, 구현 명세 W3의 1~2단계).

- 계측: pipeline.measure의 12개 식. data/cache/measure/<sha256>.npz, 요약은 data/cache/measured.parquet
- 임베딩: CSD ViT-L(스타일), SigLIP 2 base, CLIP ViT-B/16. data/cache/embed/<모델>/<sha256>.npy
- 문장 임베딩: 모델 합의 속성과 감상 개념의 prompts. data/cache/text/<모델>.json
- 모델 이름, 리비전, 가중치 sha256은 data/manifests/models.json에 남긴다.

캐시 열쇠는 이미지 파일 sha256과 모델 이름이다. 같은 파일은 다시 계산하지 않는다.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray
from PIL import Image

from pipeline.measure import MEASURED_ATTRIBUTES, measure_image

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "cache"
MODELS_FILE = ROOT / "data" / "manifests" / "models.json"

MODEL_IDS: dict[str, str] = {
    "csd": "tomg-group-umd/CSD-ViT-L",
    "siglip2": "google/siglip2-base-patch16-224",
    "clip": "openai/clip-vit-base-patch16",
}
TEXT_MODELS = ("siglip2", "clip")
CLIP_MEAN = (0.48145466, 0.4578275, 0.40821073)
CLIP_STD = (0.26862954, 0.26130258, 0.27577711)


def sha256_path(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---- 계측 캐시 -------------------------------------------------------------------
def measure_cache_path(sha: str, cache: Path = CACHE) -> Path:
    return cache / "measure" / sha[:2] / f"{sha}.npz"


def measure_cached(
    path: Path, sha: str, cache: Path = CACHE
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    p = measure_cache_path(sha, cache)
    if p.exists():
        with np.load(p) as z:
            return z["values"].astype(np.float64), z["palette"].astype(np.float64)
    with Image.open(path) as im:
        m = measure_image(im.convert("RGB"))
    values = np.array([m.values[a] for a in MEASURED_ATTRIBUTES], dtype=np.float64)
    palette = np.asarray(m.palette, dtype=np.float64)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.stem + ".tmp.npz")
    np.savez(tmp, values=values, palette=palette)
    tmp.replace(p)
    return values, palette


def write_measured_table(
    ids: Sequence[str], shas: Sequence[str], values: NDArray[np.float64], cache: Path = CACHE
) -> Path | None:
    """W3 1단계의 원값 표. pandas가 없으면 건너뛴다(릴리스는 npz 캐시를 쓴다)."""
    try:
        import pandas as pd
    except ImportError:
        return None
    df = pd.DataFrame(values, columns=list(MEASURED_ATTRIBUTES))
    df.insert(0, "sha256", list(shas))
    df.insert(0, "id", list(ids))
    out = cache / "measured.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out, index=False)
    return out


# ---- 임베딩 캐시 -----------------------------------------------------------------
def embed_cache_path(model: str, sha: str, cache: Path = CACHE) -> Path:
    return cache / "embed" / model / sha[:2] / f"{sha}.npy"


def load_vectors(model: str, shas: Sequence[str], cache: Path = CACHE) -> NDArray[np.float64]:
    missing = [s for s in shas if not embed_cache_path(model, s, cache).exists()]
    if missing:
        raise FileNotFoundError(
            f"{model} 임베딩이 {len(missing)}장 없습니다. python -m pipeline embed를 먼저 실행하세요"
        )
    return np.stack([np.load(embed_cache_path(model, s, cache)).astype(np.float64) for s in shas])


def has_vectors(model: str, shas: Sequence[str], cache: Path = CACHE) -> bool:
    return all(embed_cache_path(model, s, cache).exists() for s in shas)


def text_cache_path(model: str, cache: Path = CACHE) -> Path:
    return cache / "text" / f"{model}.json"


def load_text_vectors(model: str, sentences: Sequence[str], cache: Path = CACHE) -> NDArray[np.float64]:
    p = text_cache_path(model, cache)
    saved = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    missing = [s for s in sentences if s not in saved]
    if missing:
        raise FileNotFoundError(
            f"{model} 문장 임베딩이 없습니다: {missing[:3]}. python -m pipeline embed를 먼저 실행하세요"
        )
    return np.array([saved[s] for s in sentences], dtype=np.float64)


# ---- 모델 ------------------------------------------------------------------------
def _torch() -> Any:
    import torch

    torch.set_num_threads(max(1, os.cpu_count() or 1))
    return torch


def _pooled(out: Any) -> Any:
    """transformers 5의 get_*_features는 출력 객체를 돌려준다. 텐서면 그대로."""
    import torch

    if isinstance(out, torch.Tensor):
        return out
    for name in ("pooler_output", "image_embeds", "text_embeds"):
        v = getattr(out, name, None)
        if v is not None:
            return v
    raise TypeError(f"알 수 없는 출력 {type(out)}")


def clip_preprocess(images: Sequence[Image.Image], size: int = 224) -> Any:
    """OpenAI CLIP 전처리: 짧은 변을 size로 bicubic, 가운데 자르기, 정규화."""
    torch = _torch()
    arrs = []
    for im in images:
        im = im.convert("RGB")
        w, h = im.size
        s = size / min(w, h)
        im = im.resize((max(size, round(w * s)), max(size, round(h * s))), Image.Resampling.BICUBIC)
        w, h = im.size
        left, top = (w - size) // 2, (h - size) // 2
        im = im.crop((left, top, left + size, top + size))
        a = (np.asarray(im, dtype=np.float32) / 255.0 - np.array(CLIP_MEAN, dtype=np.float32)) / np.array(
            CLIP_STD, dtype=np.float32
        )
        arrs.append(a.transpose(2, 0, 1))
    return torch.from_numpy(np.stack(arrs))


def build_csd_module(
    width: int = 1024,
    layers: int = 24,
    heads: int = 16,
    patch: int = 14,
    resolution: int = 224,
    out_dim: int = 768,
) -> Any:
    """CSD(Somepalli 외 2024)의 구조: OpenAI CLIP ViT 시각 인코더(proj 없음) + 스타일·내용 투영.

    상태 사전의 열쇠 이름을 원 구현(backbone.*, last_layer_style, last_layer_content)과 같게 둔다.
    """
    torch = _torch()
    nn = torch.nn

    class QuickGELU(nn.Module):
        def forward(self, x: Any) -> Any:
            return x * torch.sigmoid(1.702 * x)

    class Block(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.attn = nn.MultiheadAttention(width, heads)
            self.ln_1 = nn.LayerNorm(width)
            self.mlp = nn.Sequential(
                OrderedDict(
                    [
                        ("c_fc", nn.Linear(width, width * 4)),
                        ("gelu", QuickGELU()),
                        ("c_proj", nn.Linear(width * 4, width)),
                    ]
                )
            )
            self.ln_2 = nn.LayerNorm(width)

        def forward(self, x: Any) -> Any:
            y = self.ln_1(x)
            x = x + self.attn(y, y, y, need_weights=False)[0]
            return x + self.mlp(self.ln_2(x))

    class Transformer(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.resblocks = nn.Sequential(*[Block() for _ in range(layers)])

        def forward(self, x: Any) -> Any:
            return self.resblocks(x)

    class VisionTransformer(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            scale = width**-0.5
            self.conv1 = nn.Conv2d(3, width, kernel_size=patch, stride=patch, bias=False)
            self.class_embedding = nn.Parameter(scale * torch.randn(width))
            self.positional_embedding = nn.Parameter(
                scale * torch.randn((resolution // patch) ** 2 + 1, width)
            )
            self.ln_pre = nn.LayerNorm(width)
            self.transformer = Transformer()
            self.ln_post = nn.LayerNorm(width)

        def forward(self, x: Any) -> Any:
            x = self.conv1(x)
            x = x.reshape(x.shape[0], x.shape[1], -1).permute(0, 2, 1)
            cls = self.class_embedding.to(x.dtype) + torch.zeros(x.shape[0], 1, x.shape[-1], dtype=x.dtype)
            x = torch.cat([cls, x], dim=1) + self.positional_embedding.to(x.dtype)
            x = self.ln_pre(x).permute(1, 0, 2)
            x = self.transformer(x).permute(1, 0, 2)
            return self.ln_post(x[:, 0, :])

    class CSD(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.backbone = VisionTransformer()
            self.last_layer_style = nn.Parameter(torch.randn(width, out_dim) * width**-0.5)
            self.last_layer_content = nn.Parameter(torch.randn(width, out_dim) * width**-0.5)

        def forward(self, x: Any) -> Any:
            f = self.backbone(x)
            return torch.nn.functional.normalize(f @ self.last_layer_style, dim=1, p=2)

    return CSD()


def clean_state_dict(sd: dict[str, Any]) -> dict[str, Any]:
    """체크포인트 포장(model_state_dict 등)과 'module.' 접두어를 벗긴다."""
    for key in ("model_state_dict", "state_dict", "model"):
        if key in sd and isinstance(sd[key], dict):
            sd = sd[key]
    out = {}
    for k, v in sd.items():
        while k.startswith("module."):
            k = k[len("module.") :]
        out[k] = v
    return out


def load_csd_weights(module: Any, sd: dict[str, Any]) -> dict[str, list[str]]:
    sd = clean_state_dict(sd)
    allowed_extra = {"backbone.proj"}
    res = module.load_state_dict({k: v for k, v in sd.items() if k not in allowed_extra}, strict=False)
    missing, unexpected = list(res.missing_keys), list(res.unexpected_keys)
    if missing or unexpected:
        raise RuntimeError(
            f"CSD 가중치 열쇠가 맞지 않습니다. 없는 열쇠 {missing[:5]}, 남는 열쇠 {unexpected[:5]}"
        )
    return {"ignored": sorted(k for k in sd if k in allowed_extra)}


class ImageModel:
    name: str
    model_id: str
    info: dict[str, Any]

    def images(self, batch: Sequence[Image.Image]) -> NDArray[np.float32]:
        raise NotImplementedError

    def texts(self, sentences: Sequence[str]) -> NDArray[np.float32]:
        raise NotImplementedError


def _hub_info(repo: str, filenames: Sequence[str]) -> dict[str, Any]:
    """리비전과 가중치 파일 sha256. 파일은 이미 내려받은 캐시에서 읽는다."""
    from huggingface_hub import HfApi, hf_hub_download

    info: dict[str, Any] = {"name": repo, "revision": None, "weights_file": None, "weights_sha256": None}
    try:
        mi = HfApi().model_info(repo)
        info["revision"] = mi.sha
        info["license"] = (mi.card_data or {}).get("license") if mi.card_data else None
    except Exception as e:  # 정보 조회 실패는 기록만
        info["revision_error"] = str(e)[:200]
    for fn in filenames:
        try:
            p = Path(hf_hub_download(repo, fn))
        except Exception:
            continue
        info["weights_file"] = fn
        info["weights_sha256"] = sha256_path(p)
        break
    return info


def _load_checkpoint(torch: Any, path: Path) -> Any:
    """weights_only로 읽는다. CSD 체크포인트에는 학습 인자(argparse.Namespace)와 numpy 스칼라가
    함께 들어 있어서, 그 세 가지만 허용 목록에 넣는다(get_unsafe_globals_in_checkpoint로 확인)."""
    import argparse

    allowed: list[Any] = [
        argparse.Namespace,
        (np._core.multiarray.scalar, "numpy.core.multiarray.scalar"),  # type: ignore[attr-defined]
        np.dtype,
    ]
    allowed += [getattr(np.dtypes, n) for n in dir(np.dtypes) if n.endswith("DType")]
    with torch.serialization.safe_globals(allowed):
        return torch.load(path, map_location="cpu", weights_only=True)


class CSDModel(ImageModel):
    name = "csd"

    def __init__(self, repo: str = MODEL_IDS["csd"]) -> None:
        torch = _torch()
        from huggingface_hub import hf_hub_download, list_repo_files

        self.model_id = repo
        files = list_repo_files(repo)
        pref = [f for f in files if f.endswith(".safetensors")] + [
            f for f in files if f.endswith((".bin", ".pth", ".pt", ".ckpt"))
        ]
        if not pref:
            raise RuntimeError(f"{repo}에 가중치 파일이 없습니다: {files}")
        fn = pref[0]
        path = Path(hf_hub_download(repo, fn))
        if fn.endswith(".safetensors"):
            from safetensors.torch import load_file

            sd = load_file(str(path))
        else:
            sd = _load_checkpoint(torch, path)
        self.module = build_csd_module()
        load_info = load_csd_weights(self.module, sd)
        self.module.eval()
        self.info = _hub_info(repo, [fn]) | {"load": load_info, "files": files}

    def images(self, batch: Sequence[Image.Image]) -> NDArray[np.float32]:
        torch = _torch()
        with torch.inference_mode():
            return self.module(clip_preprocess(batch)).float().numpy()

    def texts(self, sentences: Sequence[str]) -> NDArray[np.float32]:
        raise NotImplementedError("CSD에는 문장 인코더가 없습니다")


class HFModel(ImageModel):
    """transformers의 SigLIP 2, CLIP."""

    def __init__(self, name: str, repo: str) -> None:
        _torch()
        from huggingface_hub import list_repo_files
        from transformers import AutoModel, AutoProcessor

        self.name = name
        self.model_id = repo
        # main에 safetensors가 없으면 transformers가 변환 PR 리비전의 파일을 대신 받아 쓴다(CLIP이 그렇다).
        # 그러면 models.json에 적는 파일과 실제로 쓴 파일이 달라지므로, main의 파일만 쓰게 한다.
        has_st = "model.safetensors" in list_repo_files(repo)
        self.model = AutoModel.from_pretrained(repo, use_safetensors=has_st)
        self.model.eval()
        self.processor = AutoProcessor.from_pretrained(repo)
        self.info = _hub_info(repo, ["model.safetensors"] if has_st else ["pytorch_model.bin"])

    def images(self, batch: Sequence[Image.Image]) -> NDArray[np.float32]:
        torch = _torch()
        inputs = self.processor(images=[im.convert("RGB") for im in batch], return_tensors="pt")
        with torch.inference_mode():
            v = _pooled(self.model.get_image_features(**inputs))
        return v.float().numpy()

    def texts(self, sentences: Sequence[str]) -> NDArray[np.float32]:
        torch = _torch()
        if self.name == "siglip2":  # SigLIP 계열은 학습 때처럼 길이 64로 채운다
            inputs = self.processor(
                text=list(sentences), padding="max_length", max_length=64, return_tensors="pt"
            )
        else:
            inputs = self.processor(text=list(sentences), padding=True, return_tensors="pt")
        with torch.inference_mode():
            v = _pooled(self.model.get_text_features(**inputs))
        return v.float().numpy()


def load_model(name: str) -> ImageModel:
    if name == "csd":
        return CSDModel()
    return HFModel(name, MODEL_IDS[name])


# ---- 실행 ------------------------------------------------------------------------
def embed_images(
    model: ImageModel,
    items: Sequence[tuple[str, Path]],  # (sha256, 경로)
    *,
    cache: Path = CACHE,
    batch: int = 16,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    todo = [(s, p) for s, p in items if not embed_cache_path(model.name, s, cache).exists()]
    t0 = time.monotonic()
    for i in range(0, len(todo), batch):
        chunk = todo[i : i + batch]
        ims = []
        for _, p in chunk:
            with Image.open(p) as im:
                ims.append(im.convert("RGB"))
        vecs = model.images(ims)
        for (s, _), v in zip(chunk, vecs, strict=True):
            out = embed_cache_path(model.name, s, cache)
            out.parent.mkdir(parents=True, exist_ok=True)
            np.save(out, v.astype(np.float32))
        done = i + len(chunk)
        if done % (batch * 8) == 0 or done == len(todo):
            log(f"  {model.name}: {done}/{len(todo)}장 ({time.monotonic() - t0:.0f}초)")
    return {
        "computed": len(todo),
        "cached": len(items) - len(todo),
        "seconds": round(time.monotonic() - t0, 1),
    }


def flip_check(model: ImageModel, paths: Sequence[Path], n: int = 16) -> dict[str, float]:
    """가중치가 제대로 실렸는지 보는 간단한 검사: 좌우 반전본과의 코사인이 다른 그림과의 코사인보다 커야 한다."""
    paths = list(paths)[:n]
    ims = []
    for p in paths:
        with Image.open(p) as im:
            ims.append(im.convert("RGB"))
    a = model.images(ims).astype(np.float64)
    b = model.images([im.transpose(Image.Transpose.FLIP_LEFT_RIGHT) for im in ims]).astype(np.float64)
    a /= np.linalg.norm(a, axis=1, keepdims=True)
    b /= np.linalg.norm(b, axis=1, keepdims=True)
    same = float(np.mean(np.sum(a * b, axis=1)))
    cross = a @ a.T
    other = float((cross.sum() - np.trace(cross)) / max(1, len(a) * (len(a) - 1)))
    return {"flip_cos": round(same, 4), "other_cos": round(other, 4), "ok": same > other}


def embed_texts(model: ImageModel, sentences: Sequence[str], cache: Path = CACHE) -> int:
    p = text_cache_path(model.name, cache)
    saved = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    todo = [s for s in dict.fromkeys(sentences) if s not in saved]
    if todo:
        vecs = model.texts(todo)
        for s, v in zip(todo, vecs, strict=True):
            saved[s] = [float(x) for x in v]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(saved, sort_keys=True), encoding="utf-8")
    return len(todo)


def agreement_prompts(kb: Any) -> dict[str, dict[str, list[str]]]:
    """모델 합의 속성과 감상 개념의 양 끝 문장."""
    out = {}
    for c in kb.concepts:
        if c.get("tier") == "A" and c.get("kind") in {"attribute", "perception"} and c.get("prompts"):
            out[c["id"]] = {"low": list(c["prompts"]["low"]), "high": list(c["prompts"]["high"])}
    return dict(sorted(out.items()))


def save_models(infos: dict[str, dict[str, Any]], path: Path = MODELS_FILE) -> None:
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    old.update(infos)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(old, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def run(
    refs: Sequence[dict[str, Any]],
    image_paths: Sequence[Path],
    models: Sequence[str],
    *,
    kb: Any,
    cache: Path = CACHE,
    batch: int = 16,
    loader: Callable[[str], ImageModel] = load_model,
    models_file: Path = MODELS_FILE,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    shas = [r["image"]["sha256"] for r in refs]
    report: dict[str, Any] = {"started_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds")}

    # 1. 계측
    t0 = time.monotonic()
    vals = []
    for r, p in zip(refs, image_paths, strict=True):
        actual = sha256_path(p)
        if actual != r["image"]["sha256"]:
            raise RuntimeError(f"{r['id']} 이미지 sha256이 장부와 다릅니다")
        vals.append(measure_cached(p, actual, cache)[0])
    write_measured_table([r["id"] for r in refs], shas, np.stack(vals) if vals else np.zeros((0, 12)), cache)
    report["measure"] = {"images": len(vals), "seconds": round(time.monotonic() - t0, 1)}
    log(f"계측 {len(vals)}장 ({report['measure']['seconds']}초)")

    # 2. 임베딩과 문장
    prompts = agreement_prompts(kb)
    sentences = [s for p in prompts.values() for side in ("low", "high") for s in p[side]]
    infos: dict[str, dict[str, Any]] = {}
    items = list(zip(shas, image_paths, strict=True))
    for name in models:
        t1 = time.monotonic()
        try:
            model = loader(name)
        except Exception as e:
            report[name] = {"error": f"{type(e).__name__}: {e}"[:500]}
            log(f"{name} 모델을 불러오지 못했습니다: {e}")
            continue
        r = embed_images(model, items, cache=cache, batch=batch, log=log)
        r["load_seconds"] = round(time.monotonic() - t1 - r["seconds"], 1)
        r["flip_check"] = flip_check(model, image_paths)
        if name in TEXT_MODELS:
            r["sentences_computed"] = embed_texts(model, sentences, cache)
        infos[name] = model.info | {"model_id": model.model_id}
        report[name] = r
        log(f"{name}: {r}")
    if infos:
        save_models(infos, models_file)
    report["finished_at"] = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    return report
