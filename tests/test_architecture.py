"""Verify that the project's import contracts reject real violations."""

import os
import subprocess
from pathlib import Path
from shutil import copy2, copytree

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("layer", "dependency", "contract"),
    [
        ("domain", "fastapi", "Inner layers are independent of infrastructure"),
        ("application", "sqlite3", "Inner layers are independent of infrastructure"),
        ("application", "anthropic", "Inner layers are independent of infrastructure"),
        ("application", "cv2", "Inner layers are independent of infrastructure"),
        ("application", "pypdfium2", "Inner layers are independent of infrastructure"),
        ("domain", "numpy", "Inner layers are independent of infrastructure"),
        ("domain", "countersign.application.ports", "Layers depend inward"),
    ],
)
def test_import_linter_rejects_forbidden_dependency(
    tmp_path: Path, layer: str, dependency: str, contract: str
) -> None:
    src = tmp_path / "src"
    package = src / "countersign"
    copytree(PROJECT_ROOT / "src" / "countersign", package)
    config = copy2(PROJECT_ROOT / ".importlinter", tmp_path)
    (package / layer / "bad_import.py").write_text(f"import {dependency}\n", encoding="utf-8")

    result = subprocess.run(
        ["lint-imports", "--config", config, "--no-cache"],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(src)},
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert f"{contract} BROKEN" in output, output
    assert f"countersign.{layer}.bad_import -> {dependency}" in output, output
