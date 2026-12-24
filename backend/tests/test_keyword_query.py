"""
Tests for keyword_query
"""

from keywords import keyword_query


def test_only_stop_words_return_none():
    assert keyword_query("how much is it?") is None

def test_401k_stays_together():
    assert keyword_query("How much can I put in my 401(k)?") == '"401 k"'

def test_stop_words_are_left_out():
    query = keyword_query("how much taxes do I pay for 100K")
    assert query is not None
    assert '"much"' not in query
    assert '"taxes"' in query