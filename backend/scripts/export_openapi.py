"""Escribe contracts/openapi.json desde la aplicación FastAPI (Principio IV).

Uso (desde backend/):  uv run python scripts/export_openapi.py [--check] [--output RUTA]
Con --check no escribe: termina con código 1 si el archivo difiere.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# La aplicación no se conecta a nada al importarse; estas variables solo evitan avisos.
os.environ.setdefault("POWERTOOLS_TRACE_DISABLED", "true")
os.environ.setdefault("METRICS_ENABLED", "false")


def default_output() -> Path:
    in_container = Path("/contracts")
    if in_container.is_dir():
        return in_container / "openapi.json"
    return Path(__file__).resolve().parents[2] / "contracts" / "openapi.json"


def build() -> dict[str, Any]:
    from app.main import create_app

    return create_app().openapi()


def render(document: dict[str, Any]) -> str:
    return json.dumps(document, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output: Path = args.output or default_output()
    content = render(build())
    if args.check:
        current = output.read_text(encoding="utf-8") if output.exists() else ""
        if current != content:
            print(f"{output} no coincide con la aplicación; regenerar con export_openapi.py")
            return 1
        print(f"{output} está al día")
        return 0
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(content, encoding="utf-8", newline="\n")
    print(f"Escrito {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
