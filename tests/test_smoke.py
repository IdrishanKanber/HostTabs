from __future__ import annotations

import subprocess
import sys

import termdeck


def test_version() -> None:
    assert termdeck.__version__ == "0.1.0"


def test_cli_version() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "termdeck", "--version"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0
    assert result.stdout.strip() == "TermDeck 0.1.0"
