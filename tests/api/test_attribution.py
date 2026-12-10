"""저작자 표시: 퍼블릭 도메인은 표시하지 않고, CC BY 같은 라이선스는 작가와 라이선스를 함께 보여 준다."""

from api.service import attribution


def test_public_domain_has_no_attribution() -> None:
    assert attribution("Alfred Stieglitz", "CC0") is None
    assert attribution("", "Public domain") is None
    assert attribution("누구", "") is None


def test_cc_by_shows_creator_and_license() -> None:
    assert attribution("Jane Doe", "CC BY 4.0") == "Jane Doe · CC BY 4.0"
    assert attribution("", "CC BY-SA 4.0") == "CC BY-SA 4.0"


def test_code_licenses_and_rendered_screens_need_credit() -> None:
    # KB 0.4.0 화면 갈래: 디자인 시스템 코드(MIT, Apache-2.0)와 WebSight(CC BY 4.0)를 우리가 화면으로 그렸다
    assert attribution("IBM Corp.", "Apache-2.0", changed=True) == "IBM Corp. · Apache-2.0 · 다시 그림"
    assert attribution("HuggingFaceM4", "CC BY 4.0", changed=True) == "HuggingFaceM4 · CC BY 4.0 · 다시 그림"
    assert attribution("U.S. General Services Administration", "CC0", changed=True) is None


def test_ai_generated_images_are_allowed_without_credit() -> None:
    # KB 0.5.0: Codex로 만든 추상 이미지. 표기 의무는 없고 출처 이름만 'AI 생성 이미지'로 보여 준다
    from types import SimpleNamespace

    from api.service import source_name
    from pipeline.licenses import AI_GENERATED, attribution_required, is_allowed, rights_for

    assert is_allowed(AI_GENERATED)
    assert not attribution_required(AI_GENERATED)
    assert all(rights_for(AI_GENERATED).values())
    assert attribution("", AI_GENERATED) is None
    assert source_name(SimpleNamespace(source="generated")) == "AI 생성 이미지"
