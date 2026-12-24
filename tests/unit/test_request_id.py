"""Id that ties together the log lines of one HTTP request."""

import uuid

import pytest

from my_finance_mcp.observability.request_id import (
    request_id_var,
    resolve_request_id,
)


@pytest.mark.parametrize("header", ["a", "teste-1", "aZ0-" * 16])
def test_header_of_one_to_sixty_four_valid_characters_is_kept(header):
    assert resolve_request_id(header) == header


@pytest.mark.parametrize(
    "header",
    [
        None,
        "",
        "a" * 65,
        "a b",
        " a",
        "abc\n",
        "a\nb",
        "requisição",
        "a_b",
        "١٢٣",
    ],
)
def test_missing_or_malformed_header_gets_a_new_uuid4(header):
    first, second = resolve_request_id(header), resolve_request_id(header)

    for generated in (first, second):
        parsed = uuid.UUID(generated)
        assert parsed.version == 4
        assert str(parsed) == generated
    assert first != second


def test_there_is_no_request_id_outside_a_request():
    assert request_id_var.get() is None
