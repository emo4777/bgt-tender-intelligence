import pytest

from scoring.engine import score_tender


def test_neutral_tender_scores_five():
    result = score_tender("General textile supply", "Procurement of assorted materials")
    assert result.score == 5.0
    assert "neutral score" in result.explanation


def test_strong_product_fit_scores_high():
    result = score_tender(
        "Cotton poplin shirting fabric",
        "Supply of premium woven stretch shirt material and printed fabric lining",
    )
    assert result.score == 10.0
    assert "cotton" in result.positive_matches
    assert "poplin" in result.explanation


@pytest.mark.parametrize("keyword", ["wool", "aramid", "kevlar", "ballistic"])
def test_major_negative_keywords_reduce_score(keyword):
    result = score_tender(f"{keyword} textile", f"Supply of {keyword} fabric")
    assert result.score <= 3.0
    assert keyword in result.negative_matches


def test_negative_keywords_can_override_positive_fit():
    result = score_tender(
        "Cotton woven fabric",
        "Flame retardant ballistic kevlar fabric for protective uniforms",
    )
    assert result.score == 0.0
    assert result.negative_matches == ("kevlar", "ballistic", "flame retardant")


def test_matching_is_case_insensitive_and_word_bounded():
    result = score_tender("COTTON SHIRTING", "A woolly-looking pattern without wool")
    assert result.score == 5.5
    assert "wool" in result.negative_matches
    assert "shirt" not in result.positive_matches


def test_score_is_always_bounded():
    low = score_tender("Kevlar ballistic aramid wool felt", "fire resistant flame retardant")
    high = score_tender("Cotton poplin shirting woven stretch", "printed fabric lining shirt")
    assert low.score == 0.0
    assert high.score == 10.0
