import pytest

from app.chunking import by_heading, fixed_size, whole_document

DOC = """# Guide

Intro line.

## Battery

Charge it.

## Screen

Press Fn and F7.
"""


def test_whole_document_is_one_chunk():
    assert len(whole_document(DOC)) == 1


def test_by_heading_keeps_intro_and_each_section():
    chunks = by_heading(DOC)
    assert [c.heading for c in chunks] == ["", "Battery", "Screen"]
    assert chunks[2].content == "## Screen\n\nPress Fn and F7."


def test_by_heading_on_a_document_without_sections():
    assert len(by_heading("# Shipping\n\n- One.\n- Two.")) == 1


def test_fixed_size_overlaps_and_keeps_every_word():
    text = " ".join(str(i) for i in range(10))
    chunks = fixed_size(text, size=4, overlap=1)
    assert [c.content for c in chunks] == ["0 1 2 3", "3 4 5 6", "6 7 8 9"]


def test_fixed_size_rejects_overlap_as_big_as_size():
    with pytest.raises(ValueError):
        fixed_size("a b c", size=2, overlap=2)