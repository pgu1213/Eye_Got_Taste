"""임베딩 모델 코드의 모양 검사 (가중치 없이, 네트워크 없이).

- CSD 모듈의 상태 사전 열쇠가 OpenAI CLIP 시각 인코더(backbone.*)와 CSD 투영 두 개와 같은지
- 체크포인트 포장과 'module.' 접두어를 벗겨 실을 수 있는지, 열쇠가 어긋나면 멈추는지
- transformers 5의 get_*_features 출력에서 벡터를 꺼내는 방법이 CLIP과 SigLIP에 맞는지
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
from PIL import Image

torch = pytest.importorskip("torch")
transformers = pytest.importorskip("transformers")

from pipeline.embed import _pooled, build_csd_module, clip_preprocess, load_csd_weights  # noqa: E402

OPENAI_VISUAL_BLOCK = {
    "attn.in_proj_weight",
    "attn.in_proj_bias",
    "attn.out_proj.weight",
    "attn.out_proj.bias",
    "ln_1.weight",
    "ln_1.bias",
    "mlp.c_fc.weight",
    "mlp.c_fc.bias",
    "mlp.c_proj.weight",
    "mlp.c_proj.bias",
    "ln_2.weight",
    "ln_2.bias",
}


def _small() -> Any:
    return build_csd_module(width=32, layers=2, heads=4, patch=14, resolution=224, out_dim=16)


def test_csd_keys_match_openai_layout() -> None:
    keys = set(_small().state_dict())
    expected = {
        "backbone.conv1.weight",
        "backbone.class_embedding",
        "backbone.positional_embedding",
        "backbone.ln_pre.weight",
        "backbone.ln_pre.bias",
        "backbone.ln_post.weight",
        "backbone.ln_post.bias",
        "last_layer_style",
        "last_layer_content",
    } | {f"backbone.transformer.resblocks.{i}.{k}" for i in range(2) for k in OPENAI_VISUAL_BLOCK}
    assert keys == expected
    assert _small().state_dict()["backbone.positional_embedding"].shape == (257, 32)


def test_csd_load_wrapped_checkpoint_and_forward() -> None:
    src = _small()
    sd = {"model_state_dict": {f"module.{k}": v for k, v in src.state_dict().items()}, "epoch": 3}
    sd["model_state_dict"]["module.backbone.proj"] = torch.zeros(32, 16)
    dst = _small()
    info = load_csd_weights(dst, sd)
    assert info["ignored"] == ["backbone.proj"]
    ims = [
        Image.fromarray((np.random.default_rng(i).random((300, 200, 3)) * 255).astype("uint8"))
        for i in range(2)
    ]
    x = clip_preprocess(ims)
    assert tuple(x.shape) == (2, 3, 224, 224)
    src.eval()
    dst.eval()
    with torch.inference_mode():
        a, b = src(x), dst(x)
    assert torch.allclose(a, b)
    assert torch.allclose(a.norm(dim=1), torch.ones(2), atol=1e-5)


def test_csd_rejects_mismatched_checkpoint() -> None:
    sd = _small().state_dict()
    sd.pop("last_layer_style")
    with pytest.raises(RuntimeError, match="열쇠"):
        load_csd_weights(_small(), sd)


def test_pooled_features_clip_and_siglip() -> None:
    from transformers import CLIPConfig, CLIPModel, SiglipConfig, SiglipModel

    vis = {
        "hidden_size": 32,
        "intermediate_size": 37,
        "num_hidden_layers": 1,
        "num_attention_heads": 4,
        "image_size": 32,
        "patch_size": 16,
    }
    txt = {
        "hidden_size": 32,
        "intermediate_size": 37,
        "num_hidden_layers": 1,
        "num_attention_heads": 4,
        "vocab_size": 99,
        "max_position_embeddings": 16,
    }
    clip = CLIPModel(CLIPConfig(vision_config=vis, text_config=txt, projection_dim=24)).eval()
    sig = SiglipModel(SiglipConfig(vision_config=vis, text_config=txt)).eval()
    px = torch.randn(2, 3, 32, 32)
    ids = torch.randint(0, 99, (2, 8))
    with torch.inference_mode():
        assert tuple(_pooled(clip.get_image_features(pixel_values=px)).shape) == (2, 24)
        assert tuple(_pooled(clip.get_text_features(input_ids=ids)).shape) == (2, 24)
        assert tuple(_pooled(sig.get_image_features(pixel_values=px)).shape) == (2, 32)
        assert tuple(_pooled(sig.get_text_features(input_ids=ids)).shape) == (2, 32)
