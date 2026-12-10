"""Static sanity: every relative import in the integration must resolve.

Catches mistakes like `from . import protocol` when the module actually
lives in the `api` subpackage — such an error breaks the whole integration
at import time in Home Assistant (all entities go unavailable).
"""

from __future__ import annotations

import ast
from pathlib import Path

PKG = Path(__file__).resolve().parents[1] / "custom_components" / "zota_lux"


def _exists(module_parts: list[str]) -> bool:
    base = PKG.joinpath(*module_parts)
    return base.with_suffix(".py").exists() or (base / "__init__.py").exists()


def test_relative_imports_resolve() -> None:
    problems: list[str] = []
    for py in PKG.rglob("*.py"):
        tree = ast.parse(py.read_text(encoding="utf-8"))
        rel = py.relative_to(PKG).parts  # путь модуля внутри пакета
        pkg_depth = len(rel) - 1  # сколько точек нужно для родителя
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom) or node.level == 0:
                continue
            # уровень: 1 = текущий пакет, 2 = родитель и т.д.
            base = rel[: pkg_depth - (node.level - 1)] if node.level > 1 else rel[:pkg_depth]
            target = list(base) + (node.module.split(".") if node.module else [])
            if not _exists(target):
                problems.append(
                    f"{py.name}:{node.lineno} -> from {'.' * node.level}"
                    f"{node.module or ''} import ... (нет модуля {'/'.join(target)})"
                )
    assert not problems, "\n".join(problems)
