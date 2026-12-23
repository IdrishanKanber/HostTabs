import re
import sys
from pathlib import Path

src = Path(SPECPATH) / "src"
package = src / "termdeck"
metadata = (package / "__init__.py").read_text(encoding="utf-8")
version = re.search(r'^__version__\s*=\s*"([^"]+)"', metadata, re.MULTILINE).group(1)

analysis = Analysis([str(package / "__main__.py")], pathex=[str(src)])
pyz = PYZ(analysis.pure)
options = dict(name="TermDeck", console=False, upx=False)

if sys.platform == "darwin":
    exe = EXE(pyz, analysis.scripts, exclude_binaries=True, **options)
    files = COLLECT(exe, analysis.binaries, analysis.datas, name="TermDeck", upx=False)
    app = BUNDLE(
        files,
        name="TermDeck.app",
        version=version,
        bundle_identifier="io.github.idrishankanber.termdeck",
        info_plist={
            "NSLocalNetworkUsageDescription": (
                "TermDeck, cihazlarınıza bağlanmak için yerel ağ erişimi ister."
            ),
        },
    )
else:
    exe = EXE(pyz, analysis.scripts, analysis.binaries, analysis.datas, **options)
