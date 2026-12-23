from __future__ import annotations

import subprocess
import sys

import hosttabs


def test_version() -> None:
    assert hosttabs.__version__ == "0.1.0"


def test_cli_version() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "hosttabs", "--version"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0
    assert result.stdout.strip() == "HostTabs 0.1.0"
