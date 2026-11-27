# PyInstaller spec for the desktop app (Windows and macOS).
#
#   pip install . pyinstaller
#   pyinstaller packaging/openpnid.spec --noconfirm
#
# Build from an environment where the package is installed: the data files
# are taken from the installed packages, the same set the wheel carries.
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

PACKAGES = ["openpnid", "eip", "learn", "suite"]

datas = []
hidden = []
for pkg in PACKAGES:
    datas += collect_data_files(pkg)
    hidden += collect_submodules(pkg)
# The help pages: installed as the data-only package `openpnid_docs`.
datas += collect_data_files("openpnid_docs", include_py_files=False)
# Libraries that read their own data files at run time.
for lib in ("reportlab", "ezdxf", "svglib", "jsonschema_specifications"):
    datas += collect_data_files(lib)

a = Analysis(
    ["openpnid_app.py"],
    pathex=[],
    datas=datas,
    hiddenimports=hidden,
    excludes=["tkinter", "pytest", "fitz", "pymupdf"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="OpenPnID",
    # Windows: a console window shows the address and stays as the way to
    # stop it. macOS: no terminal; the start page has a quit button.
    console=sys.platform == "win32",
    disable_windowed_traceback=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="OpenPnID")

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="OpenPnID.app",
        bundle_identifier="io.github.openpnid",
        info_plist={
            "CFBundleName": "OpenPnID",
            "CFBundleDisplayName": "OpenPnID",
            "CFBundleShortVersionString": "0.1.0",
            "NSHighResolutionCapable": True,
        },
    )
