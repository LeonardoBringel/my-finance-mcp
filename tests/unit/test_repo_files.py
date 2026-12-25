"""Static checks on the versioned files of the repository."""

import subprocess
import tomllib
from pathlib import Path

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[2]

# Built by concatenation so this file does not match its own patterns.
FORBIDDEN_REFERENCES = ("docs" + "/", "." + "specs")


def tracked_files() -> list[Path]:
    output = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        text=True,
    ).stdout
    return [ROOT / name for name in output.split("\0") if name]


def test_pyproject_does_not_declare_alembic():
    content = (ROOT / "pyproject.toml").read_text().lower()

    assert "alembic" not in content


def pyproject() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text())


def requirement_names(specifiers: list[str]) -> set[str]:
    return {Requirement(specifier).name for specifier in specifiers}


def test_pyproject_pins_mcp_sdk_to_major_version_2():
    assert "mcp>=2.3,<3" in pyproject()["project"]["dependencies"]


def test_pyproject_declares_tzdata():
    dependencies = pyproject()["project"]["dependencies"]

    assert "tzdata" in requirement_names(dependencies)


def test_pyproject_declares_pyjwt_directly():
    assert "pyjwt>=2.10" in pyproject()["project"]["dependencies"]


def test_pyproject_declares_token_cli_script():
    scripts = pyproject()["project"]["scripts"]

    assert scripts["my-finance-mcp-token"] == "my_finance_mcp.cli:main"


def test_dev_group_declares_jsonschema():
    dev = pyproject()["dependency-groups"]["dev"]

    assert "jsonschema" in requirement_names(dev)


def test_lockfile_does_not_contain_alembic():
    content = (ROOT / "uv.lock").read_text().lower()

    assert "alembic" not in content


def test_repo_has_no_migration_files():
    assert not (ROOT / "alembic.ini").exists()
    assert not (ROOT / "alembic").exists()
    assert not (ROOT / "migrations").exists()


def test_tracked_files_do_not_reference_internal_documents():
    files = [path for path in tracked_files() if path.name != ".gitignore"]

    assert files
    offenders = []
    for path in files:
        if not path.is_file():
            continue
        content = path.read_text(errors="ignore")
        for reference in FORBIDDEN_REFERENCES:
            if reference in content:
                offenders.append(f"{path.relative_to(ROOT)}: {reference}")

    assert offenders == []


def readme() -> str:
    return (ROOT / "README.md").read_text()


def test_readme_documents_token_issue_command_and_days():
    content = readme()

    assert (
        "docker exec -it my-finance-mcp my-finance-mcp-token issue "
        "--username <username>"
    ) in content
    assert "--days" in content
    assert "MCP_TOKEN_MAX_DAYS" in content


def test_readme_documents_claude_code_authorization_header():
    assert (
        '--header "Authorization: Bearer ${MY_FINANCE_MCP_TOKEN}"' in readme()
    )


def readme_section(title: str) -> str:
    _, _, rest = readme().partition(f"\n## {title}\n")
    return rest.partition("\n## ")[0]


def test_readme_documents_the_rate_limit():
    section = readme_section("Limite de chamadas")

    for text in ("RATE_LIMIT_PER_MINUTE", "por usuário", "60 s"):
        assert text in section
    assert (
        "RATE_LIMITED: Limite de 30 chamadas por minuto atingido. "
        "Tente de novo em 12 segundos."
    ) in section


def test_readme_documents_the_log_and_how_to_filter_it():
    section = readme_section("Logs")

    for field in ("request_id", "duration_ms", "user_id", "X-Request-ID"):
        assert field in section
    assert "docker logs my-finance-mcp 2>&1 | jq" in section
    assert 'select(.request_id == "' in section


def test_readme_tells_which_error_text_the_log_keeps():
    section = " ".join(readme_section("Logs").split())

    assert "De uma exceção saem o tipo e a pilha, sem a mensagem." in section
    assert "o log traz o motivo do PostgreSQL" in section


def test_readme_documents_tracing_with_the_langfuse_headers():
    section = readme_section("Tracing")

    assert "TRACING_ENABLED=true" in section
    assert "OTEL_EXPORTER_OTLP_ENDPOINT=" in section
    assert (
        "OTEL_EXPORTER_OTLP_HEADERS=Authorization=Bearer <secret-key>,"
        "langfuse-project-id=<project-id>,x-langfuse-ingestion-version=4"
    ) in section
    assert "127.0.0.1" in section


def test_readme_documents_revocation_by_token_version_and_secret():
    content = readme()

    assert "token_version" in content
    assert "troca de senha" in content
    assert "MCP_TOKEN_SECRET" in content
