"""양식 보강(collect-styles)과 양식 개념 묶기의 작은 규칙들."""

from pipeline.collect import load_strata
from pipeline.style_lane import maker_key, stratum_for, style_query, term_count
from pipeline.styles import term_union_count


def test_maker_key_merges_name_variants():
    assert maker_key("Marked by Martin-Guillaume Biennais") == "martin-guillaume biennais"
    assert maker_key("Martin-Guillaume Biennais (French, 1764-1843)") == "martin-guillaume biennais"
    assert maker_key("Meissen Porcelain Manufactory,") == "meissen porcelain manufactory"
    assert maker_key("") == ""


def test_stratum_for_follows_strata_priority():
    strata = load_strata()
    assert stratum_for({"artwork_type_title": "Painting", "classification_titles": []}, strata) == "painting"
    poster = {"artwork_type_title": "Print", "classification_titles": ["poster", "lithograph"]}
    assert stratum_for(poster, strata) == "poster_book"
    assert stratum_for({"artwork_type_title": "Print", "classification_titles": ["etching"]}, strata) == "print"
    assert stratum_for({"artwork_type_title": "Sculpture", "classification_titles": []}, strata) is None


def test_style_query_uses_exact_keyword():
    q = style_query("Art Nouveau")
    assert {"term": {"style_titles.keyword": "Art Nouveau"}} in q["bool"]["filter"]


def test_term_counts_are_per_reference():
    refs = [
        {"institution_terms": {"style": ["Aesthetic Movement", "Aestheticism"]}},
        {"institution_terms": {"style": ["Aestheticism"]}},
        {"institution_terms": {"style": []}},
    ]
    assert term_union_count(refs, ["Aesthetic Movement", "Aestheticism"]) == 2
    assert term_count(refs, "aestheticism") == 2
