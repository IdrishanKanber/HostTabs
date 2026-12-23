import re
import sys
from pathlib import Path

src = Path(SPECPATH) / "src"
package = src / "hosttabs"
metadata = (package / "__init__.py").read_text(encoding="utf-8")
version = re.search(r'^__version__\s*=\s*"([^"]+)"', metadata, re.MULTILINE).group(1)

analysis = Analysis(
    [str(package / "__main__.py")], pathex=[str(src)], datas=[(str(package / "icon.ico"), "hosttabs")]
)
pyz = PYZ(analysis.pure)
options = dict(name="HostTabs", console=False, upx=False)
if sys.platform == "win32":
    options["icon"] = str(package / "icon.ico")

if sys.platform == "darwin":
    exe = EXE(pyz, analysis.scripts, exclude_binaries=True, **options)
    files = COLLECT(exe, analysis.binaries, analysis.datas, name="HostTabs", upx=False)
    app = BUNDLE(
        files,
        name="HostTabs.app",
        icon=str(package / "icon.icns"),
        version=version,
        bundle_identifier="io.github.idrishankanber.hosttabs",
        info_plist={
            "NSLocalNetworkUsageDescription": (
                "HostTabs, cihazlarınıza bağlanmak için yerel ağ erişimi ister."
            ),
        },
    )
else:
    exe = EXE(pyz, analysis.scripts, analysis.binaries, analysis.datas, **options)
