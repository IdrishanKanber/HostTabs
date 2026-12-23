from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path
from tempfile import NamedTemporaryFile


def data_dir(
    env: Mapping[str, str] | None = None, platform: str | None = None, home: Path | None = None
) -> Path:
    if env is None:
        env = os.environ
    if override := env.get("HOSTTABS_HOME"):
        return Path(override)
    platform = platform or sys.platform
    home = home or Path.home()
    if platform == "win32":
        return Path(env.get("APPDATA") or home / "AppData" / "Roaming") / "HostTabs"
    if platform == "darwin":
        return home / "Library" / "Application Support" / "HostTabs"
    return Path(env.get("XDG_DATA_HOME") or home / ".local" / "share") / "hosttabs"


def copy_old_settings(folder: Path) -> None:
    """On the first start, take over the settings saved under the old name TermDeck."""
    old_name = {"HostTabs": "TermDeck", "hosttabs": "termdeck"}.get(folder.name)
    if old_name is None or folder.exists():
        return
    for name in ("settings.json", "window.ini"):
        source = folder.with_name(old_name) / name
        with suppress(OSError):  # the program also starts without them
            if source.is_file():
                shutil.copyfile(source, ensure_dir(folder) / name)


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def atomic_write_bytes(path: Path, data: bytes) -> None:
    temporary: Path | None = None
    try:
        with NamedTemporaryFile(dir=ensure_dir(path.parent), delete=False) as temp:
            temporary = Path(temp.name)
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temporary, path)
    except BaseException:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        raise
