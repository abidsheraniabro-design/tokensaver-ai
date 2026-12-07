from __future__ import annotations

import pytest

from tokensaver.tokens import TokenCounter, count_tokens


def test_heuristic_counter_counts_words_and_punctuation() -> None:
    counter = TokenCounter("heuristic")
    assert counter.count("") == 0
    assert counter.count(None) == 0
    assert counter.count("hello world") == 2
    assert counter.count("hello, world!") == 4
    assert counter.name == "heuristic:regex-v1"
    assert counter.exact is False


def test_unknown_preference_is_rejected() -> None:
    with pytest.raises(ValueError):
        TokenCounter("bogus")


def test_auto_counter_reports_its_backend() -> None:
    counter = TokenCounter("auto")
    assert counter.name
    assert isinstance(counter.exact, bool)
    assert counter.count("def foo(): pass") > 0


def test_count_tokens_helper() -> None:
    assert count_tokens("one two three") >= 3
    assert count_tokens("") == 0


def test_describe() -> None:
    described = TokenCounter("heuristic").describe()
    assert described == {"name": "heuristic:regex-v1", "exact": False}
