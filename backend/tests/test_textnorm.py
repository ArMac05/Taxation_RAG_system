"""
Tests for normalize() in textnorm.py
"""

from textnorm import normalize


def test_cap_to_low():
    assert normalize("Standard Deduction") == "standard deduction"


def test_extra_spaces():
    assert normalize("filing   status\noptions") == "filing status options"


def test_apostrophe():
    assert normalize("don\u2019t") == "don't"