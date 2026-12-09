"""Choosing the judge's model and reading a text-only judge's verdict. No model calls."""

import pytest

from app.llm import DEFAULT_REQUESTS_PER_MINUTE, rate_limiter_for
from evals.faithfulness import (
    FaithfulnessVerdict,
    JudgeReplyNotJson,
    uses_structured_output,
    verdict_from_text,
)


def test_each_model_has_its_own_rate_limiter():
    agent = rate_limiter_for("gemini-3.5-flash-lite")
    judge = rate_limiter_for("gemma-4-31b-it")
    assert agent is not judge
    assert agent is rate_limiter_for("gemini-3.5-flash-lite")


def test_gemma_is_paced_slower_than_flash_lite():
    assert rate_limiter_for("gemma-4-31b-it").requests_per_second < (
        rate_limiter_for("gemini-3.1-flash-lite").requests_per_second
    )
    assert rate_limiter_for("some-new-model").requests_per_second == pytest.approx(
        DEFAULT_REQUESTS_PER_MINUTE / 60
    )


def test_only_gemma_uses_the_text_reply():
    assert uses_structured_output("gemini-3.5-flash-lite")
    assert uses_structured_output("gemini-3.1-flash-lite")
    assert not uses_structured_output("gemma-4-31b-it")


def test_a_verdict_is_read_from_text_around_it():
    text = 'Checking the claims.\n```json\n{"unsupported_claims": ["15% fee"], "faithful": false}\n```'
    assert verdict_from_text(text) == FaithfulnessVerdict(
        unsupported_claims=["15% fee"], faithful=False
    )


def test_a_reply_without_json_is_not_a_verdict():
    with pytest.raises(JudgeReplyNotJson):
        verdict_from_text("The answer looks faithful to me.")
