"""F03 T1 (R1) : le générateur de références sans numpy reproduit les fixtures commitées.

`tests/features/make_reference.py` calcule les valeurs attendues en fractions exactes, sans numpy
ni pandas, pour que les tests des indicateurs ne se vérifient pas eux-mêmes.
"""

from __future__ import annotations

import ast
import os
import shutil
import subprocess
import sys
from pathlib import Path

GENERATOR = Path(__file__).resolve().parent / "make_reference.py"
FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "features"


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(GENERATOR), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        # Sortie du générateur en UTF-8 quelle que soit la console (cp1252 sous Windows).
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        check=False,
    )


def test_reference_fixtures_up_to_date() -> None:
    """`--check` régénère en mémoire et compare octet pour octet aux fixtures commitées."""
    result = _run("--check")

    assert result.returncode == 0, result.stderr
    assert (FIXTURES_DIR / "indicators_reference.json").is_file()


def test_check_detects_modified_fixture(tmp_path: Path) -> None:
    """Une fixture modifiée à la main fait sortir `--check` en 1."""
    copy = tmp_path / "features"
    shutil.copytree(FIXTURES_DIR, copy)
    target = copy / "indicators_reference.json"
    text = target.read_text(encoding="utf-8")
    target.write_text(text.replace('"ema10"', '"ema10_edited"', 1), encoding="utf-8")

    result = _run("--check", "--out", str(copy))

    assert result.returncode == 1
    assert "indicators_reference.json" in result.stderr


def test_check_detects_missing_fixture(tmp_path: Path) -> None:
    result = _run("--check", "--out", str(tmp_path / "absent"))

    assert result.returncode == 1


def test_generator_imports_no_numpy() -> None:
    """Le générateur n'importe ni numpy ni pandas : les références sont indépendantes."""
    tree = ast.parse(GENERATOR.read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])

    assert not roots & {"numpy", "pandas", "tradinghelper"}, roots
