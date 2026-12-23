"""Enforces the layer rules from AGENTS.md. Do not edit."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src" / "hosttabs"

THIRD_PARTY = {"PySide6", "pyte", "paramiko", "serial", "cryptography"}

# layer -> top-level modules it must never import
FORBIDDEN: dict[str, set[str]] = {
    "domain": {"hosttabs.application", "hosttabs.infrastructure", "hosttabs.ui", "hosttabs.app"}
    | THIRD_PARTY,
    "application": {"hosttabs.infrastructure", "hosttabs.ui", "hosttabs.app"} | THIRD_PARTY,
    "infrastructure": {"hosttabs.ui", "hosttabs.app", "PySide6"},
    "ui": {"hosttabs.infrastructure", "hosttabs.app", "pyte", "paramiko", "serial", "cryptography"},
}


def _module_name(path: Path) -> str:
    rel = path.relative_to(SRC.parent).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _imports(path: Path, package: str | None = None) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    if package is None:
        package = _module_name(path)
        if path.name != "__init__.py":
            package = package.rsplit(".", 1)[0]
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")
                if node.level > 1:
                    base = base[: -(node.level - 1)]
                prefix = ".".join(base)
                target = f"{prefix}.{node.module}" if node.module else prefix
                if node.module is None:
                    found.extend(f"{target}.{alias.name}" for alias in node.names)
                else:
                    found.append(target)
            elif node.module:
                found.append(node.module)
    return found


def _violates(name: str, forbidden: set[str]) -> bool:
    return any(name == f or name.startswith(f + ".") for f in forbidden)


def _layer_files() -> list[tuple[str, Path]]:
    files: list[tuple[str, Path]] = []
    for layer in FORBIDDEN:
        layer_dir = SRC / layer
        if layer_dir.is_dir():
            files.extend((layer, p) for p in sorted(layer_dir.rglob("*.py")))
    return files


def test_layers_exist() -> None:
    for layer in FORBIDDEN:
        assert (SRC / layer / "__init__.py").is_file(), f"missing package: hosttabs.{layer}"


@pytest.mark.parametrize(
    ("layer", "path"),
    _layer_files(),
    ids=lambda v: str(v.relative_to(SRC)) if isinstance(v, Path) else v,
)
def test_layer_imports(layer: str, path: Path) -> None:
    bad = [name for name in _imports(path) if _violates(name, FORBIDDEN[layer])]
    assert not bad, f"{path.relative_to(SRC)} ({layer}) must not import: {bad}"


def test_rules_detect_violation(tmp_path: Path) -> None:
    """Self-check: the parser resolves absolute and relative imports."""
    probe = tmp_path / "probe.py"
    probe.write_text(
        "from ..infrastructure import fs\nimport paramiko\nfrom hosttabs.domain import models\n",
        encoding="utf-8",
    )
    names = _imports(probe, package="hosttabs.ui")
    assert "hosttabs.infrastructure" in names
    assert "paramiko" in names
    assert not _violates("hosttabs.domain.models", FORBIDDEN["ui"])
    assert _violates("hosttabs.infrastructure", FORBIDDEN["ui"])
