#!/bin/bash
# Builds PdfEdit.app (Apple silicon) and PdfEdit-<version>-mac.zip from pdfedit.py, on a Mac.
# Used by .github/workflows/mac.yml (tests) and release.yml (releases).
set -euo pipefail
python -m pip install --quiet pymupdf==2.2 pillow==13.0.0 fonttools==4.69.1 pyinstaller   # (as in the Windows version)
v=$(sed -n 's/^APP_VERSION = "\([0-9][0-9.]*\)".*/\1/p' pdfedit.py | head -1)
python - <<'PY'
from PIL import Image
Image.open("PdfEdit.ico").convert("RGBA").resize((1024, 1024), Image.LANCZOS).save("PdfEdit.icns")
PY
pyinstaller --noconfirm --windowed --name PdfEdit --icon PdfEdit.icns \
  --osx-bundle-identifier com.navidlukas.pdfedit --paths . --hidden-import pdfedit \
  --collect-all pymupdf --collect-submodules fontTools \
  --add-data "pdfedit.py:." --add-data "PdfEdit.ico:." mac/pdfedit_mac.py
python - "$v" <<'PY'
import plistlib, sys
v = sys.argv[1]; p = "dist/PdfEdit.app/Contents/Info.plist"; d = plistlib.load(open(p, "rb"))
d.update(CFBundleShortVersionString=v, CFBundleVersion=v, NSHighResolutionCapable=True,
         LSMinimumSystemVersion="12.0", NSHumanReadableCopyright="AGPL-3.0",
         CFBundleDocumentTypes=[{"CFBundleTypeName": "PDF document", "CFBundleTypeRole": "Editor",
                                 "LSHandlerRank": "Alternate", "LSItemContentTypes": ["com.adobe.pdf"]}])
plistlib.dump(d, open(p, "wb"))
PY
codesign --force --deep --sign - dist/PdfEdit.app           # ad hoc: Apple silicon runs only signed apps
codesign --verify --deep --strict dist/PdfEdit.app
(cd dist && ditto -c -k --keepParent PdfEdit.app "../PdfEdit-$v-mac.zip")
ls -l "PdfEdit-$v-mac.zip"
