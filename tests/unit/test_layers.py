"""The inner layers do not depend on the MCP server nor on the HTTP routes."""

import ast
from importlib.util import resolve_name
from pathlib import Path

import pytest

import my_finance_mcp

PACKAGE_DIR = Path(my_finance_mcp.__file__).parent
INNER_LAYERS = ("domain", "data", "services")
OUTER_LAYERS = ("my_finance_mcp.server", "my_finance_mcp.api")


def _outer_imports(source: str, package: str) -> list[str]:
    """Outer-layer modules named by any import, at any depth of the source."""
    names = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            relative = "." * node.level + (node.module or "")
            module = resolve_name(relative, package)
            # "from my_finance_mcp import server" names the layer in the alias.
            names += [f"{module}.{alias.name}" for alias in node.names]
    return [
        name
        for name in names
        if any(f"{name}.".startswith(f"{layer}.") for layer in OUTER_LAYERS)
    ]


@pytest.mark.parametrize("layer", INNER_LAYERS)
def test_inner_layer_does_not_import_the_outer_ones(layer):
    files = sorted((PACKAGE_DIR / layer).rglob("*.py"))
    assert files

    found = {}
    for path in files:
        parents = path.parent.relative_to(PACKAGE_DIR).parts
        package = ".".join(("my_finance_mcp", *parents))
        imports = _outer_imports(path.read_text(encoding="utf-8"), package)
        if imports:
            found[str(path.relative_to(PACKAGE_DIR))] = imports

    assert found == {}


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
    assert len(_outer_imports(source, "my_finance_mcp.domain")) == 1
