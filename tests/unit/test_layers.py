"""Imports that the inner layers, and the whole package, must not have."""

import ast
from importlib.util import resolve_name
from pathlib import Path

import pytest

import my_finance_mcp

PACKAGE_DIR = Path(my_finance_mcp.__file__).parent
INNER_LAYERS = ("domain", "data", "services")
OUTER_LAYERS = ("my_finance_mcp.server", "my_finance_mcp.api")


def _imported_names(source: str, package: str) -> list[str]:
    """Full names of every import, at any depth of the source."""
    names = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            relative = "." * node.level + (node.module or "")
            module = resolve_name(relative, package)
            # "from my_finance_mcp import server" names the layer in the alias.
            names += [f"{module}.{alias.name}" for alias in node.names]
    return names


def _is_outer(name: str) -> bool:
    return any(f"{name}.".startswith(f"{layer}.") for layer in OUTER_LAYERS)


def _is_fastapi_or_private_starlette(name: str) -> bool:
    root, *rest = name.split(".")
    return root == "fastapi" or (
        root == "starlette" and any(part.startswith("_") for part in rest)
    )


def _imports_below(directory: Path, is_forbidden) -> dict[str, list[str]]:
    """Forbidden imports by file, for the files that have any."""
    files = sorted(directory.rglob("*.py"))
    assert files

    found = {}
    for path in files:
        parents = path.parent.relative_to(PACKAGE_DIR).parts
        package = ".".join(("my_finance_mcp", *parents))
        names = _imported_names(path.read_text(encoding="utf-8"), package)
        forbidden = [name for name in names if is_forbidden(name)]
        if forbidden:
            found[str(path.relative_to(PACKAGE_DIR))] = forbidden
    return found


@pytest.mark.parametrize("layer", INNER_LAYERS)
def test_inner_layer_does_not_import_the_outer_ones(layer):
    assert _imports_below(PACKAGE_DIR / layer, _is_outer) == {}


def test_source_imports_neither_fastapi_nor_private_starlette_modules():
    assert _imports_below(PACKAGE_DIR, _is_fastapi_or_private_starlette) == {}


@pytest.mark.parametrize(
    "source",
    [
        "import my_finance_mcp.server.runtime",
        "import my_finance_mcp.api as api",
        "from my_finance_mcp.server import app",
        "from my_finance_mcp.api.errors import ApiError",
        "from my_finance_mcp import server",
        "from ..server.runtime import ToolRuntime",
        "def late():\n    from my_finance_mcp.server import app",
        "if TYPE_CHECKING:\n    from my_finance_mcp.server import app",
    ],
)
def test_every_form_of_outer_import_is_found(source):
    [name] = _imported_names(source, "my_finance_mcp.domain")

    assert _is_outer(name)


@pytest.mark.parametrize(
    ("source", "forbidden"),
    [
        ("import fastapi", True),
        ("from fastapi.responses import JSONResponse", True),
        ("from starlette._utils import get_route_path", True),
        ("from starlette import _utils", True),
        ("from starlette.routing import Route", False),
    ],
)
def test_only_fastapi_and_private_starlette_imports_are_refused(
    source, forbidden
):
    [name] = _imported_names(source, "my_finance_mcp")

    assert _is_fastapi_or_private_starlette(name) is forbidden
