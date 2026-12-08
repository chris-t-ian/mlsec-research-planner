"""quote_matches: exact substring after normalisation, no fuzzy matching (decision 3)."""

from __future__ import annotations

import pytest

from mlsec_planner.contracts import normalize_for_quote_match, quote_matches


@pytest.mark.parametrize(
    ("quote", "passage"),
    [
        (
            "membership inference attacks against generative models",
            "We study membership infer-\nence attacks against generative models in detail.",
        ),
        (
            "the classifier fits the shadow data",
            "Here the classi\ufb01er \ufb01ts the shadow data well.",
        ),
        (
            'the so-called "shadow model" approach',
            "We follow the so-called \u201cshadow model\u201d approach.",
        ),
        ("the attacker's reference data", "We assume the attacker\u2019s reference data is fixed."),
        ("a 10-20 point drop in AUC", "This yields a 10\u201320 point drop in AUC overall."),
        ("an em-dash - inside text", "An em-dash \u2014 inside text."),
        ("attack success rate stays high", "the attack   success\n\trate  stays   high"),
        ("GEN-LRA OUTPERFORMS DCR", "In our runs Gen-LRA outperforms DCR on Adult."),
    ],
    ids=[
        "line-break-hyphen",
        "ligature",
        "curly-double-quotes",
        "curly-apostrophe",
        "en-dash",
        "em-dash",
        "extra-whitespace",
        "case",
    ],
)
def test_matches_after_normalisation(quote: str, passage: str) -> None:
    assert quote_matches(quote, passage)


@pytest.mark.parametrize(
    ("quote", "passage"),
    [
        (
            "the attack works well when the model overfits",
            "Membership inference succeeds mainly on overfitted models.",
        ),
        (
            "membership inference attacks against discriminative models",
            "We study membership inference attacks against generative models in detail.",
        ),
    ],
    ids=["paraphrase", "one-changed-word"],
)
def test_no_match(quote: str, passage: str) -> None:
    assert not quote_matches(quote, passage)


def test_normalisation_is_idempotent() -> None:
    text = "Classi\ufb01er \u201cX\u201d \u2013 infer-\nence   Y"
    once = normalize_for_quote_match(text)
    assert normalize_for_quote_match(once) == once
