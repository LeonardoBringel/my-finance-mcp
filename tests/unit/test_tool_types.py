"""JSON schema of the shared tool argument types."""

import ast
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

from my_finance_mcp.server import tools
from my_finance_mcp.server.tools._types import (
    CategoryNames,
    CategoryTypeFilter,
    EndDate,
    StartDate,
    TrendCategories,
    YearMonth,
)


def test_start_date_schema_is_a_date_with_its_description():
    schema = TypeAdapter(StartDate).json_schema()

    assert schema["format"] == "date"
    assert schema["description"] == "Início do período, inclusivo."


def test_end_date_schema_is_a_date_with_its_description():
    schema = TypeAdapter(EndDate).json_schema()

    assert schema["format"] == "date"
    assert schema["description"] == "Fim do período, inclusivo."


def test_category_type_filter_accepts_the_four_types_and_null():
    schema = TypeAdapter(CategoryTypeFilter).json_schema()

    enum_branch = next(b for b in schema["anyOf"] if "enum" in b)
    assert sorted(enum_branch["enum"]) == [
        "ambos",
        "entrada",
        "investimento",
        "saida",
    ]
    assert {"type": "null"} in schema["anyOf"]
    assert schema["description"] == (
        "Filtra pelo tipo bruto da categoria. Omitido, retorna todas."
    )


def test_year_month_accepts_a_four_digit_year_and_a_two_digit_month():
    assert TypeAdapter(YearMonth).validate_python("2026-09") == "2026-09"


@pytest.mark.parametrize("value", ["2026-13", "2026-9", "26-09"])
def test_year_month_rejects_values_outside_yyyy_mm(value):
    with pytest.raises(ValidationError):
        TypeAdapter(YearMonth).validate_python(value)


def test_trend_categories_accepts_null_and_up_to_five_names():
    adapter = TypeAdapter(TrendCategories)
    names = ["Mercado", "Lazer", "Saúde", "Moradia", "Viagem"]

    assert adapter.validate_python(None) is None
    assert adapter.validate_python(names) == names


def test_trend_categories_rejects_six_names():
    with pytest.raises(ValidationError):
        TypeAdapter(TrendCategories).validate_python(
            ["Mercado", "Lazer", "Saúde", "Moradia", "Viagem", "Pets"]
        )


def test_trend_categories_schema_is_a_list_of_up_to_five_texts_or_null():
    schema = TypeAdapter(TrendCategories).json_schema()

    array_branch = next(b for b in schema["anyOf"] if b.get("type") == "array")
    assert array_branch["items"] == {"type": "string"}
    assert array_branch["maxItems"] == 5
    assert {"type": "null"} in schema["anyOf"]
    assert schema["description"] == (
        "Categorias a detalhar. Omitido, usa os totais."
    )


TEN_NAMES = [f"Categoria {i}" for i in range(10)]


def test_category_names_accepts_null_and_up_to_ten_names():
    adapter = TypeAdapter(CategoryNames)

    assert adapter.validate_python(None) is None
    assert adapter.validate_python(TEN_NAMES) == TEN_NAMES


def test_category_names_rejects_eleven_names():
    with pytest.raises(ValidationError):
        TypeAdapter(CategoryNames).validate_python([*TEN_NAMES, "Pets"])


def test_category_names_schema_is_a_list_of_up_to_ten_texts_or_null():
    schema = TypeAdapter(CategoryNames).json_schema()

    array_branch = next(b for b in schema["anyOf"] if b.get("type") == "array")
    assert array_branch["items"] == {"type": "string"}
    assert array_branch["maxItems"] == 10
    assert {"type": "null"} in schema["anyOf"]
    assert schema["description"] == "Nomes das categorias, como o usuário vê."


def test_tools_package_does_not_import_the_mcp_sdk():
    source = Path(tools.__file__).read_text()

    imported = [
        node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.Import, ast.ImportFrom))
    ]
    assert imported == []
