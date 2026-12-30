"""Private, read-only qualification. Never run or source a file from the PKG."""
import hashlib
import json
import os
import pathlib
import plistlib
import stat
import subprocess
import sys
import tempfile

Path = pathlib.Path
PKG = "Liberty-Download-Manager-0.2.0-Mac-ARM64.pkg"
SIZE = 3464846
SHA = "8c8bc45b52e519bc060e7e929a9e1b1b12783195e241226aa43a31881c365d22"
EXPECTED = {
    "LibertyDownloadManager": "a6a87cf5e7a4d3d723d63a30ecc081bad6c73d403766d55e4d8681941f0332ee",
    "LibertyEngine": "ec5a369683dafd3c01ef2e22743ee383bf532c39dceee63386abb4dc28642f77"
}
APP = "Liberty Download Manager.app"
BUNDLE = "com.libertymusicsoftware.downloadmanager"


def check(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_pkg(path):
    check(not path.is_symlink() and path.is_file(), "Expected an ordinary package file")
    check(path.name == PKG and path.stat().st_size == SIZE and digest(path) == SHA, "Wrong Mac candidate")


def expand(pkg, out):
    verify_pkg(pkg)
    subprocess.run(["/usr/sbin/pkgutil", "--expand-full", str(pkg), str(out)], check=True)
    apps = list(out.rglob("*.app"))
    check(len(apps) == 1 and apps[0].name == APP and apps[0].parent.name == "Payload", "Unexpected package layout")
    app = apps[0]
    check(not any(p.is_symlink() for p in out.rglob("*")), "Unexpected symlink")
    check(list(app.parent.iterdir()) == [app], "Unexpected payload")
    expected = {"Contents", "Contents/Info.plist", "Contents/MacOS", "Contents/Resources",
                "Contents/Resources/Liberty.icns"} | {"Contents/MacOS/"+exe for exe in EXPECTED}
    check({str(x.relative_to(app)) for x in app.rglob("*")} == expected, "Unexpected bundle contents")
    info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    for key, value in {"CFBundleIdentifier": BUNDLE, "CFBundleShortVersionString": "0.2.0",
                       "CFBundleVersion":"2", "CFBundleExecutable":"LibertyDownloadManager",
                       "CFBundlePackageType":"APPL", "LSMinimumSystemVersion":"13.0"}.items():
        check(info.get(key) == value, "Incorrect "+key)
    for exe, sha in EXPECTED.items():
        binary = app / "Contents/MacOS" / exe
        check(binary.is_file() and stat.S_IMODE(binary.stat().st_mode) == 0o755, "Invalid binary permissions")
        check(digest(binary) == sha, "Binary mismatch")
        check(subprocess.check_output(["/usr/bin/lipo","-archs",str(binary)]).strip() == b"arm64", "arm64 required")
        # Standalone Mach-O files have local signatures. Verify the isolated copy
        # of each executable, not an unsigned bundle's resource seal.
        with tempfile.TemporaryDirectory() as isolated:
            standalone = Path(isolated)/exe
            standalone.write_bytes(binary.read_bytes())
            standalone.chmod(0o755)
            subprocess.run(["/usr/bin/codesign","--verify","--verbose=2",str(standalone)],check=True)
            desc = subprocess.check_output(["/usr/bin/codesign","-dvvv",str(standalone)],stderr=subprocess.STDOUT)
            check(b"adhoc" in desc.lower(), "Missing local signature")
    print("Verified original 0.2.0 PKG, bundle, two arm64 executables and local signatures.")
    return app
