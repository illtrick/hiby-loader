# PyInstaller onedir bundle (TR-2.1). Build via build.ps1, not directly.
a = Analysis(
    ["main.py"],
    pathex=["."],
    datas=[("ui", "ui"), ("assets", "assets")],
    hiddenimports=[
        "hibyloader",
        "webview.platforms.winforms",
        "webview.platforms.edgechromium",
    ],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, name="HibyLoader", console=False,
          icon="assets\\logo.ico", exclude_binaries=True)
coll = COLLECT(exe, a.binaries, a.datas, name="HibyLoader")
