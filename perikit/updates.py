"""Look for a newer version on GitHub, download it, check it, and put it in place."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import REPOSITORY, __version__, shell, storage
from .transport import DeviceError

API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
FILES = {"win32": "Perikit-Windows.exe", "darwin": "Perikit-macOS.dmg"}
BUNDLES = ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/ca-bundle.pem",
           "/etc/ssl/cert.pem")


@dataclass(frozen=True)
class Release:
    version: str
    page: str
    notes: str = ""
    file: str = ""
    url: str = ""
    size: int = 0
    sha256: str = ""


def number(version: str) -> tuple[int, ...]:
    parts = version.strip().lstrip("vV").split("-")[0].split(".")
    return tuple(int(p) if p.isdigit() else 0 for p in (parts + ["0", "0"])[:3])


def packaged() -> bool:
    """Installed from a download, so an update can replace it."""
    return bool(getattr(sys, "frozen", False))


def _open(url: str, timeout: float = 15):
    if not url.startswith("https://"):
        raise DeviceError("The update address is not secure.")
    context = ssl.create_default_context()
    if not context.cert_store_stats()["x509_ca"]:      # the packaged Python may look in another system's folder
        for name in BUNDLES:
            if Path(name).is_file():
                context.load_verify_locations(name)
                break
    request = urllib.request.Request(url, headers={"User-Agent": f"Perikit/{__version__}"})
    return urllib.request.urlopen(request, timeout=timeout, context=context)


def latest(open_url=_open) -> Release | None:
    """The newest release when it is newer than this app."""
    try:
        with open_url(API) as reply:
            data = json.loads(reply.read(2_000_000))
        version = str(data["tag_name"])
        if number(version) <= number(__version__):
            return None
        wanted = FILES.get(sys.platform, "Perikit-Linux.run")
        asset = next((a for a in data.get("assets", []) if a.get("name") == wanted), {})
        digest = str(asset.get("digest") or "")
        return Release(version.lstrip("vV"), str(data.get("html_url", "")), str(data.get("body") or ""), wanted if asset else "",
                       str(asset.get("browser_download_url", "")), int(asset.get("size", 0)),
                       digest.removeprefix("sha256:") if digest.startswith("sha256:") else "")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:            # nothing published yet
            return None
        raise DeviceError(f"GitHub did not answer the update check ({exc.code}).") from exc
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise DeviceError("Could not check for updates. Is this computer online?") from exc


def clean() -> None:
    """Remove the installer of an earlier update. On Windows it can still be in use; the next start gets it."""
    shutil.rmtree(storage.DATA / "update", ignore_errors=True)


def download(release: Release, progress=lambda percent: None, open_url=_open) -> Path:
    """Fetch the installer and compare it with the checksum GitHub lists for it."""
    if not release.url or not release.sha256:
        raise DeviceError("This release has no file for this computer that can be checked. Open the download page instead.")
    clean()
    path = storage.DATA / "update" / Path(release.file).name
    seen, done = hashlib.sha256(), 0
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open_url(release.url, 60) as reply, path.open("wb") as out:
            while block := reply.read(1 << 18):
                out.write(block)
                seen.update(block)
                done += len(block)
                progress(min(100, done * 100 // max(1, release.size)))
    except OSError as exc:
        raise DeviceError("The download stopped. Try again.") from exc
    if seen.hexdigest() != release.sha256:
        path.unlink()
        raise DeviceError("The downloaded file is damaged, so it was not installed. Try again.")
    return path


def install(path: Path) -> None:
    """Start the installer for the folder this app runs from. The caller then quits the app."""
    here = Path(sys.executable).resolve().parent
    if sys.platform == "win32":
        subprocess.Popen([str(path), "/SILENT", "/CLOSEAPPLICATIONS", f"/DIR={here}"],
                         creationflags=subprocess.DETACHED_PROCESS)
        return
    if sys.platform == "darwin":
        app = here.parents[1]                          # Perikit.app/Contents/MacOS
        script = '''while kill -0 "$1" 2>/dev/null; do sleep 0.3; done
volume=$(mktemp -d); hdiutil attach -quiet -nobrowse -mountpoint "$volume" "$2" || exit 1
ditto "$volume/Perikit.app" "$3.new" && mv "$3" "$3.old" && mv "$3.new" "$3" && rm -rf "$3.old"
hdiutil detach -quiet "$volume"; open "$3"'''
        command = ["/bin/sh", "-c", script, "perikit-update", str(os.getpid()), str(path), str(app)]
    else:
        command = ["/bin/sh", str(path), "--update", str(here), "--after", str(os.getpid())]
    subprocess.Popen(command, env=shell.environment(), start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
