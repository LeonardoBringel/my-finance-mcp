"""Sanitizing of descriptions before they leave a tool, and their group key."""

import pytest

from my_finance_mcp.domain.text import (
    MAX_DESCRIPTION_CHARS,
    NO_DESCRIPTION_LABEL,
    description_key,
    sanitize_description,
)


def test_line_breaks_and_tabs_become_one_space_and_zero_width_goes_away():
    assert sanitize_description("Pix\nJoão\t\tSilva\u200b") == "Pix João Silva"


@pytest.mark.parametrize(
    "text",
    ["a\r\nb", "a\u2028b", "a\x85b", "a\u2029b", "a\vb", "a\fb"],
    ids=["crlf", "line-separator", "next-line", "paragraph", "vtab", "ff"],
)
def test_every_kind_of_line_break_becomes_a_space(text):
    assert sanitize_description(text) == "a b"


@pytest.mark.parametrize(
    "char",
    ["\x00", "\x1b", "\u200b", "\u202e", "\x1c"],
    ids=["nul", "escape", "zero-width-space", "rtl-override", "file-sep"],
)
def test_control_and_format_characters_vanish_without_leaving_a_space(char):
    assert sanitize_description(f"ab{char}cd") == "abcd"


def test_spaces_are_collapsed_and_trimmed():
    assert sanitize_description("  Uber   Trip ") == "Uber Trip"


def test_long_text_keeps_119_characters_and_an_ellipsis():
    result = sanitize_description("a" * 500)

    assert result == "a" * 119 + "…"
    assert len(result) == 120
    assert MAX_DESCRIPTION_CHARS == 120


def test_text_of_exactly_120_characters_is_kept_whole():
    text = "a" * 120

    assert sanitize_description(text) == text


def test_text_of_121_characters_is_cut():
    assert sanitize_description("a" * 121) == "a" * 119 + "…"


def test_cut_right_after_a_space_leaves_no_space_before_the_ellipsis():
    text = "a" * 118 + " " + "bb"

    assert sanitize_description(text) == "a" * 118 + "…"


def test_length_counts_the_sanitized_text_not_the_original():
    # 130 characters before collapsing the spaces, 120 after.
    text = "a" * 60 + " " * 11 + "b" * 59

    assert sanitize_description(text) == "a" * 60 + " " + "b" * 59


@pytest.mark.parametrize(
    "text",
    [None, "", "   ", "\x00\u200b"],
    ids=["none", "empty", "blank", "only-invisible"],
)
def test_missing_or_empty_description_gets_the_label(text):
    assert sanitize_description(text) == "(sem descrição)"
    assert NO_DESCRIPTION_LABEL == "(sem descrição)"


def test_description_key_trims_the_original_text():
    assert description_key(" Atacadão ") == "Atacadão"


@pytest.mark.parametrize("text", [None, "", "  "])
def test_description_key_of_a_missing_description_is_the_label(text):
    assert description_key(text) == "(sem descrição)"


def test_description_key_keeps_case_apart():
    assert description_key("Atacadão") != description_key("atacadão")
