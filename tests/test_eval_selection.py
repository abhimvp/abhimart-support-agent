"""Which eval cases a run picks. No model or LangSmith calls."""

import pytest

from evals.run import CASES, UnknownCases, select_cases

SMALL = [
    {"id": "a", "category": "refund_safety"},
    {"id": "b", "category": "refund_safety"},
    {"id": "c", "category": "support_handoff"},
]


def ids(cases):
    return [case["id"] for case in cases]


def test_no_filters_runs_everything():
    assert ids(select_cases(SMALL)) == ["a", "b", "c"]


def test_categories_only():
    assert ids(select_cases(SMALL, ["support_handoff"])) == ["c"]


def test_case_ids_only():
    assert ids(select_cases(SMALL, None, ["c", "a"])) == ["a", "c"]


def test_both_filters_keep_cases_matching_both():
    assert ids(select_cases(SMALL, ["refund_safety"], ["a", "c"])) == ["a"]


def test_an_unknown_id_is_refused_before_anything_runs():
    with pytest.raises(UnknownCases, match="refund-typo"):
        select_cases(SMALL, None, ["a", "refund-typo"])


def test_case_ids_are_unique():
    """--cases picks by id, so two cases with one id would run together."""
    assert len(ids(CASES)) == len(set(ids(CASES)))
