"""Descriptions as they may leave a tool, and the key that groups them.

Descriptions are free text, sometimes typed by third parties (a Pix
description), and reach the client's language model. Before leaving a tool
they become one short line without invisible characters; filters, search
and grouping always use the original text.
"""

import unicodedata

NO_DESCRIPTION_LABEL = "(sem descrição)"
MAX_DESCRIPTION_CHARS = 120

_ELLIPSIS = "…"
_LINE_BREAKS = str.maketrans(dict.fromkeys("\n\r\t\v\f\x85\u2028\u2029", " "))
_REMOVED_CATEGORIES = {"Cc", "Cf"}


def sanitize_description(text: str | None) -> str:
    """One line of at most 120 characters, or the label when nothing is left.

    Line breaks become spaces, so "Pix\\nJoão" reads "Pix João"; every
    other control or format character (zero-width, direction overrides) is
    dropped.
    """
    if text is None:
        return NO_DESCRIPTION_LABEL
    spaced = text.translate(_LINE_BREAKS)
    visible = "".join(
        ch
        for ch in spaced
        if unicodedata.category(ch) not in _REMOVED_CATEGORIES
    )
    clean = " ".join(visible.split())
    if len(clean) > MAX_DESCRIPTION_CHARS:
        kept = clean[: MAX_DESCRIPTION_CHARS - 1].rstrip()
        clean = kept + _ELLIPSIS
    return clean or NO_DESCRIPTION_LABEL


def description_key(text: str | None) -> str:
    """Original description without outer spaces, case and accents kept."""
    if text is None:
        return NO_DESCRIPTION_LABEL
    return text.strip() or NO_DESCRIPTION_LABEL
