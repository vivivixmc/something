from app.matching import (
    best_article,
    extract_article_candidates,
    looks_like_article,
    match_article,
    match_rank,
)


def test_exact_match():
    result = match_article("5320-2402010-10", "5320240201010")
    assert result.kind == "exact"
    assert result.score == 100


def test_variant_match_same_base_number():
    result = match_article("5320-3502110-10", "5320-3502110")
    assert result.kind == "variant"
    assert result.score >= 84


def test_analog_match_neighbouring_number():
    result = match_article("5320-2402010-10", "53205-2402010-10", "Редуктор задний")
    assert result.kind in {"analog", "variant"}
    assert result.score >= 70


def test_unrelated_match_is_low():
    result = match_article("5320-3502110-10", "5320-2402010-10")
    assert result.kind in {"related", "analog"}
    assert result.score < 80


def test_match_rank_order():
    assert match_rank("exact") < match_rank("variant") < match_rank("analog") < match_rank("related")


def test_best_article_skips_product_titles():
    title = "Кулак разжимной для а/м КАМАЗ задний правый 5320-3502110-10 (ЧКПЗ)"
    assert best_article(title, None) == "5320-3502110-10"


def test_best_article_prefers_clean_value():
    assert best_article("5320-3502110-10", "some title") == "5320-3502110-10"


def test_looks_like_article():
    assert looks_like_article("5320-3502110-10")
    assert looks_like_article("500A2905410")
    assert not looks_like_article("Кулак разжимной задний правый")
    assert not looks_like_article("5320-3502110-10 кулак разжимной")
    assert not looks_like_article("123")


def test_extract_article_candidates():
    text = "Редуктор 5320-2402010-10, аналог 53205-2402010-10, а/м КАМАЗ"
    candidates = extract_article_candidates(text)
    assert "5320-2402010-10" in candidates
    assert "53205-2402010-10" in candidates
    assert all("а/м" not in c for c in candidates)
