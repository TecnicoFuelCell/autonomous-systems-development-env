# PyInstaller spec: one folder holding the tfc-devenman executable (the app, and
# `tfc-devenman cli ...` for the command line) with Python, Qt and FluentQt inside.
# Build on the oldest supported system (Ubuntu 24.04); see packaging/build.sh.

import glob
import os

from PyInstaller.utils.hooks import collect_all, collect_data_files

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

datas = collect_data_files("tfc_devenman")
binaries = []
hiddenimports = ["tfc_devenman.cli", "tfc_devenman.gui.main"]
fluent_datas, fluent_binaries, fluent_hidden = collect_all("fluentqt")
datas += fluent_datas
binaries += fluent_binaries
hiddenimports += fluent_hidden

# Qt's X11 platform plugin needs these and not every Ubuntu desktop has them. They go
# next to Qt's own libraries, where the plugin looks first.
XCB_LIBS = ["libxcb-cursor.so.0", "libxcb-icccm.so.4", "libxcb-image.so.0", "libxcb-keysyms.so.1",
            "libxcb-render-util.so.0", "libxkbcommon-x11.so.0"]
for name in XCB_LIBS:
    found = glob.glob(f"/usr/lib/*-linux-gnu/{name}") + glob.glob(f"/usr/lib/{name}")
    if found:
        binaries.append((found[0], "PySide6/Qt/lib"))
    else:
        print(f"warning: {name} not found on the build machine; install it before building")

a = Analysis(
    [os.path.join(SPECPATH, "entry.py")],
    pathex=[os.path.join(ROOT, "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "PyInstaller"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="tfc-devenman",
    strip=False,
    upx=False,
    console=True,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="tfc-devenman")
