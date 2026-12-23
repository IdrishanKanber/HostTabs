from __future__ import annotations

import configparser
import os
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtGui import QImageReader

import hosttabs

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "hosttabs.spec"
PACKAGE = ROOT / "src" / "hosttabs"


def test_version_is_the_same_everywhere() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["version"] == hosttabs.__version__


# --- hosttabs.spec ---


class Step:
    """Stands for Analysis, PYZ, EXE, COLLECT and BUNDLE of PyInstaller."""

    def __init__(self, *args: Any, **options: Any) -> None:
        self.args = args
        self.options = options
        self.pure, self.scripts, self.binaries, self.datas = object(), object(), object(), object()


def run_spec(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, platform: str) -> dict[str, Step]:
    steps: dict[str, Step] = {}

    def recorder(name: str) -> Any:
        def create(*args: Any, **options: Any) -> Step:
            assert name not in steps, f"{name} twice"
            steps[name] = Step(*args, **options)
            return steps[name]

        return create

    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.chdir(tmp_path)  # the spec must not depend on the current folder
    names = ("Analysis", "PYZ", "EXE", "COLLECT", "BUNDLE")
    code = compile(SPEC.read_text(encoding="utf-8"), str(SPEC), "exec")
    exec(code, {"SPECPATH": str(ROOT), "SPEC": str(SPEC), **{n: recorder(n) for n in names}})
    return steps


@pytest.mark.parametrize("platform", ["win32", "linux", "darwin"])
def test_spec(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, platform: str) -> None:
    steps = run_spec(monkeypatch, tmp_path, platform)
    [script] = steps["Analysis"].args[0]
    assert (ROOT / script).samefile(ROOT / "src" / "hosttabs" / "__main__.py")
    exe = steps["EXE"].options
    assert exe["name"] == "HostTabs"
    assert exe["console"] is False  # no black window on Windows
    # UPX damages Qt libraries, and virus scanners do not like it.
    assert exe["upx"] is False


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_one_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, platform: str) -> None:
    steps = run_spec(monkeypatch, tmp_path, platform)
    assert steps.keys() == {"Analysis", "PYZ", "EXE"}
    analysis = steps["Analysis"]
    for part in (steps["PYZ"], analysis.scripts, analysis.binaries, analysis.datas):
        assert part in steps["EXE"].args
    assert not steps["EXE"].options.get("exclude_binaries", False)


def test_mac_app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # A one-file program inside an .app is not supported by macOS security.
    steps = run_spec(monkeypatch, tmp_path, "darwin")
    analysis, exe, collect, bundle = (steps[n] for n in ("Analysis", "EXE", "COLLECT", "BUNDLE"))
    assert exe.options["exclude_binaries"] is True
    assert analysis.binaries not in exe.args
    for part in (exe, analysis.binaries, analysis.datas):
        assert part in collect.args
    assert collect.options["upx"] is False
    assert collect in bundle.args
    assert bundle.options["name"] == "HostTabs.app"
    assert bundle.options["version"] == hosttabs.__version__
    assert bundle.options["bundle_identifier"] == "io.github.idrishankanber.hosttabs"
    # macOS shows this text when the program connects to a device for the first time.
    assert "yerel ağ" in bundle.options["info_plist"]["NSLocalNetworkUsageDescription"]


def test_icon(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for platform in ("win32", "linux", "darwin"):
        steps = run_spec(monkeypatch, tmp_path, platform)
        # The running program looks for the icon next to app.py.
        [(source, folder)] = steps["Analysis"].options["datas"]
        assert Path(source).samefile(PACKAGE / "icon.ico")
        assert folder == "hosttabs"
        if platform == "win32":
            assert Path(steps["EXE"].options["icon"]).samefile(PACKAGE / "icon.ico")
        if platform == "darwin":
            assert Path(steps["BUNDLE"].options["icon"]).samefile(PACKAGE / "icon.icns")


def test_icon_sizes() -> None:
    ico = QImageReader(str(PACKAGE / "icon.ico"))
    sizes = []
    for index in range(ico.imageCount()):
        assert ico.jumpToImage(index)
        image = ico.read()
        assert image.pixelColor(0, 0).alpha() == 0  # round corners
        assert image.pixelColor(image.width() // 2, 0).alpha() == 255
        sizes.append(image.width())
    assert sizes == [16, 32, 48, 64, 128, 256]
    icns = (PACKAGE / "icon.icns").read_bytes()
    assert icns[:4] == b"icns"
    assert int.from_bytes(icns[4:8]) == len(icns)


def test_linux_desktop_file() -> None:
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str  # type: ignore[assignment,method-assign]
    parser.read(ROOT / "linux" / "hosttabs.desktop", encoding="utf-8")
    entry = parser["Desktop Entry"]
    assert entry["Exec"] == "HostTabs"
    assert (ROOT / "linux" / f"{entry['Icon']}.png").is_file()


# --- hosttabs --self-test REPORT ---


RUN = """
import logging
code = main(sys.argv[1:])
# Windows cannot delete the temporary folder while a log file in it is open.
assert not [h for h in logging.getLogger().handlers if isinstance(h, logging.FileHandler)]
raise SystemExit(code)
"""


def self_test(tmp_path: Path, patch: str = "") -> tuple[subprocess.CompletedProcess[str], str]:
    temporary = tmp_path / "tmp"
    temporary.mkdir()
    report = tmp_path / "rapor.txt"
    code = "import sys\nfrom hosttabs.__main__ import main\n" + patch
    folders = dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(temporary))
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", code + RUN] + ["--self-test", str(report)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        env={
            **os.environ,
            **folders,
            "HOSTTABS_HOME": str(tmp_path / "home"),
            "QT_QPA_PLATFORM": "offscreen",
        },
    )
    # It must not touch the files of the user, and it cleans up.
    assert not (tmp_path / "home").exists()
    assert [p.name for p in temporary.iterdir()] == []
    return result, report.read_text(encoding="utf-8")


def test_self_test(tmp_path: Path) -> None:
    result, report = self_test(tmp_path)
    assert result.returncode == 0, report
    assert report.strip() == f"HostTabs {hosttabs.__version__} OK"


BROKEN = {
    "translation": """
from PySide6.QtCore import QTranslator
QTranslator.load = lambda *args: False
""",
    "icon": """
from PySide6.QtGui import QIcon, QPixmap
QIcon.pixmap = lambda *args: QPixmap()
""",
    "encryption": """
from hosttabs.infrastructure.encrypted_file import EncryptedFile
def broken(self, password):
    raise RuntimeError("no crypto")
EncryptedFile.unlock = broken
""",
    "content": """
from hosttabs.infrastructure.encrypted_file import EncryptedFile
from hosttabs.domain.models import Library
EncryptedFile.load = lambda self: Library()
""",
    "serial": """
import serial.tools.list_ports
def broken(*args):
    raise RuntimeError("no serial")
serial.tools.list_ports.comports = broken
""",
    "window": """
from hosttabs.ui.main_window import MainWindow
def broken(self):
    raise RuntimeError("no window")
MainWindow.start = broken
""",
    "missing module": """
sys.modules["paramiko"] = None
""",
}


@pytest.mark.parametrize("part", BROKEN)
def test_self_test_finds_problems(tmp_path: Path, part: str) -> None:
    result, report = self_test(tmp_path, BROKEN[part])
    assert result.returncode == 1
    assert "OK" not in report
    assert "Traceback" in report  # a windowed program has no other way to tell


def test_self_test_is_not_offered_to_users() -> None:
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "hosttabs", "--help"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0
    assert "self-test" not in result.stdout
