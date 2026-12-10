"""Only the database and repositories packages may import sqlite3 (NFR-04, NFR-05)."""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "basket_analytics"
SQL_PACKAGES = {"database", "repositories"}


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module.split(".")[0])
    return found


def test_only_data_access_packages_import_sqlite3():
    offenders = [
        str(path.relative_to(SRC))
        for path in SRC.rglob("*.py")
        if path.relative_to(SRC).parts[0] not in SQL_PACKAGES and "sqlite3" in _imports(path)
    ]
    assert offenders == []


def test_models_do_not_import_pandas_at_module_level():
    for path in (SRC / "models").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        top_level = {
            alias.name for node in tree.body if isinstance(node, ast.Import) for alias in node.names
        }
        assert "pandas" not in top_level, path.name


def test_no_sql_is_built_with_f_strings_from_parameters_outside_whitelists():
    """Every f-string that contains SQL keywords must only interpolate whitelisted names."""
    # Names that are either whitelisted identifiers (sort_by is checked against
    # SORT_COLUMNS first) or values formatted into *parameters*, not SQL text.
    allowed_names = {
        "savepoint",
        "SORT_COLUMNS",
        "sort_by",
        "direction",
        "columns",
        "self",
        "int",
        "member_number",
        "iso",
        "new_member",
        "new_date",
    }
    problems = []
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.JoinedStr):
                text = "".join(v.value for v in node.values if isinstance(v, ast.Constant))
                if any(
                    k in text.upper()
                    for k in (
                        "SELECT ",
                        "UPDATE ",
                        "DELETE ",
                        "INSERT ",
                        "WHERE ",
                        "ORDER BY",
                        "SAVEPOINT",
                        "PRAGMA",
                    )
                ):
                    for value in node.values:
                        if isinstance(value, ast.FormattedValue):
                            names = {n.id for n in ast.walk(value.value) if isinstance(n, ast.Name)}
                            if not names <= allowed_names:
                                problems.append(f"{path.name}:{node.lineno} {names}")
    assert problems == []


def _module_imports(path: Path) -> set[str]:
    """Full dotted module names imported by a file."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
    return found


def test_algorithms_are_pure_domain_code():
    """Algorithms use only the standard library: no pandas, SQL, services or I/O layers."""
    for path in (SRC / "algorithms").rglob("*.py"):
        for module in _module_imports(path):
            if module.startswith("basket_analytics"):
                assert module.startswith("basket_analytics.algorithms"), (path.name, module)
            else:
                assert module.split(".")[0] in {
                    "__future__",
                    "collections",
                    "dataclasses",
                    "functools",
                    "heapq",
                    "itertools",
                    "typing",
                }, (path.name, module)


def test_services_depend_on_ports_not_adapters():
    """Services see repositories only through ports; only bootstrap names SQLite adapters."""
    forbidden = (
        "basket_analytics.database",
        "basket_analytics.repositories.sqlite",
        "basket_analytics.bootstrap",
    )
    offenders = [
        f"{path.name}: {module}"
        for path in (SRC / "services").rglob("*.py")
        for module in _module_imports(path)
        if module.startswith(forbidden)
        or module in {"basket_analytics.repositories"}  # package re-exports the adapters
    ]
    assert offenders == []


def test_dashboard_has_no_sql_or_data_access():
    """Pages talk to services only: no database, repositories, ingestion or sqlite3 imports."""
    forbidden = (
        "sqlite3",
        "basket_analytics.database",
        "basket_analytics.repositories",
        "basket_analytics.ingestion",
        "basket_analytics.algorithms",
    )
    offenders = [
        f"{path.name}: {module}"
        for path in (SRC / "frontend").rglob("*.py")
        for module in _module_imports(path)
        if module.startswith(forbidden)
    ]
    assert offenders == []
