"""Build the download for the system this runs on, into dist/."""
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK, DIST = ROOT / "build", ROOT / "dist"
APP = "Perikit" if sys.platform == "darwin" else "perikit"
# Qt parts this app never uses. They are most of the download's size.
UNUSED = ("Qt6Network", "Qt6Qml", "Qt6Quick", "Qt6Pdf", "Qt6VirtualKeyboard", "Qt6Sql", "Qt6Test",
          "opengl32sw", "/translations/", "/tls/", "/networkinformation/", "/platforminputcontexts/libqtvirtual",
          "qeglfs", "qlinuxfb", "qminimal", "qvkkhr", "qvnc", "egldeviceintegrations", "/plugins/generic/", "libqgtk3",
          *(f"imageformats/{lib}q{name}" for lib in ("", "lib") for name in ("tiff", "webp", "jpeg", "gif", "icns", "tga", "wbmp")))
sys.path.insert(0, str(ROOT))

from perikit import __version__  # noqa: E402


def run(*command, **options) -> None:
    print("+", *command, flush=True)
    subprocess.run([str(c) for c in command], check=True, **options)


def icon() -> Path:
    """The window icon as a bitmap in the size each system wants."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QGuiApplication, QIcon
    app = QGuiApplication([])
    path = WORK / "perikit.png"
    QIcon(str(ROOT / "perikit/ui/icons/app.svg")).pixmap(QSize(512, 512)).save(str(path))
    del app
    if sys.platform == "win32":
        from PIL import Image
        Image.open(path).save(path.with_suffix(".ico"), sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    return path


def bundle() -> Path:
    WORK.mkdir(exist_ok=True)
    data = [f"--add-data={ROOT / 'perikit' / name}{os.pathsep}{target}" for name, target in (
        ("models.json", "perikit"), ("layout.json", "perikit"), ("via.json.xz", "perikit"), ("shapes.json.xz", "perikit"),
        ("devices.json.xz", "perikit"), ("devices.rules", "perikit"),
        ("gnome", "perikit/gnome"), ("ui/icons", "perikit/ui/icons"))]
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--onedir", "--name", APP,
        "--icon", icon(), "--distpath", WORK / "out", "--workpath", WORK / "tmp", "--specpath", WORK,
        "--hidden-import=PySide6.QtSvg", *(["--hidden-import=hid"] if sys.platform != "linux" else []),
        *(["--osx-bundle-identifier=io.github.hasiiib.perikit"] if sys.platform == "darwin" else []),
        *(f"--exclude-module={m}" for m in ("PySide6.QtNetwork", "PySide6.QtQml", "tkinter", "unittest", "PIL")),
        *data, ROOT / "perikit/__main__.py")
    out = WORK / "out" / (f"{APP}.app" if sys.platform == "darwin" else APP)
    if sys.platform != "darwin":       # a Mac bundle is sealed; removing files would break its signature
        for path in sorted(out.rglob("*"), reverse=True):
            if path.is_file() and any(word in path.as_posix() for word in UNUSED):
                path.unlink()
    return out


def drop_orphans(out: Path) -> None:
    """Remove libraries that only the removed Qt parts needed."""
    libraries = {p.name: p for p in (out / "_internal").glob("lib*.so*")}
    wanted, queue = {n for n in libraries if n.startswith("libpython")}, []
    queue = [p for p in out.rglob("*") if p.is_file() and not p.is_symlink() and p.name not in libraries and
             p.open("rb").read(4) == b"\x7fELF"] + [libraries[n] for n in wanted]
    while queue:
        listed = subprocess.run(["readelf", "-d", str(queue.pop())], capture_output=True, text=True).stdout
        for name in re.findall(r"\(NEEDED\).*\[(.+)\]", listed):
            if name in libraries and name not in wanted:
                wanted.add(name)
                queue.append(libraries[name])
    for name in libraries.keys() - wanted:
        libraries[name].unlink()


def linux(out: Path) -> Path:
    drop_orphans(out)
    for name in ("LICENSE", "packaging/uninstall.sh"):
        shutil.copy(ROOT / name, out)
    shutil.copy(ROOT / "perikit/ui/icons/app.svg", out / "perikit.svg")
    payload = WORK / "payload.tar.xz"
    with tarfile.open(payload, "w:xz", preset=6) as tar:
        tar.add(out, "perikit", filter=lambda item: (setattr(item, "uid", 0), setattr(item, "gid", 0),
                                                     setattr(item, "uname", "root"), setattr(item, "gname", "root"), item)[-1])
    target = DIST / "Perikit-Linux.run"
    head = (ROOT / "packaging/install.sh").read_text(encoding="utf-8").replace("@VERSION@", __version__)
    target.write_bytes(head.replace("@LINES@", str(head.count("\n") + 1)).encode() + payload.read_bytes())
    target.chmod(0o755)
    return target


def windows(out: Path) -> Path:
    places = [Path(os.environ[name]) for name in ("ProgramFiles(x86)", "ProgramFiles") if name in os.environ]
    compiler = shutil.which("iscc") or next((p for place in places for p in sorted(place.glob("Inno Setup */ISCC.exe"))), None)
    if not compiler:
        sys.exit("Inno Setup is not installed.")
    run(compiler, f"/DVersion={__version__}", f"/DSource={out}", f"/DRoot={ROOT}", f"/O{DIST}", ROOT / "packaging/windows.iss")
    return DIST / "Perikit-Windows.exe"


def mac(out: Path) -> Path:
    folder, target = WORK / "dmg", DIST / "Perikit-macOS.dmg"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    run("ditto", out, folder / out.name)
    (folder / "Applications").symlink_to("/Applications")
    for left in (4, 3, 2, 1, 0):       # now and then the system still holds the new image: "Resource busy"
        try:
            run("hdiutil", "create", "-volname", "Perikit", "-srcfolder", folder, "-ov", "-format", "UDZO", target)
            break
        except subprocess.CalledProcessError:
            if not left:
                raise
            time.sleep(5)
    return target


if __name__ == "__main__":
    DIST.mkdir(exist_ok=True)
    made = {"win32": windows, "darwin": mac}.get(sys.platform, linux)(bundle())
    print(f"{made}  {made.stat().st_size / 1e6:.1f} MB")
