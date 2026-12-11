"""Capas del Principio VII (T131)."""

from __future__ import annotations

import re
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"
SQL = re.compile(r"\b(SELECT|INSERT INTO|UPDATE\s+\w+\s+SET|DELETE FROM)\b")


def _files(folder: str) -> list[Path]:
    return sorted((APP / folder).rglob("*.py"))


def _imports(path: Path, module: str) -> bool:
    text = path.read_text(encoding="utf-8")
    return bool(re.search(rf"^\s*(from|import)\s+{module}\b", text, re.M))


def test_no_fastapi_in_services_or_repositories() -> None:
    offenders = [
        p for f in ("services", "repositories") for p in _files(f) if _imports(p, "fastapi")
    ]
    assert offenders == []


def test_psycopg_only_in_db_and_repositories() -> None:
    allowed = {APP / "db.py", *(_files("repositories"))}
    offenders = [p for p in APP.rglob("*.py") if p not in allowed and _imports(p, "psycopg")]
    assert offenders == []


def test_no_sql_outside_repositories() -> None:
    allowed = {APP / "db.py", *(_files("repositories"))}
    offenders = [
        p
        for p in APP.rglob("*.py")
        if p not in allowed and SQL.search(p.read_text(encoding="utf-8"))
    ]
    assert offenders == []


def test_routers_do_not_touch_the_database() -> None:
    offenders = [p for p in _files("routers") if _imports(p, r"app\.(db|repositories)")]
    assert offenders == []
