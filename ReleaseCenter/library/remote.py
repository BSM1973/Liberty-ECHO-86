"""Private, encrypted, temporary Studio delivery exchange; no bank is uploaded as a public artifact."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import time
import unicodedata
import zipfile

REPO = "BSM1973/Liberty-ECHO-86"
PART = 512 * 1024 * 1024
MAX_PARTS = 256
TAG = re.compile(r"studio-private-[0-9a-f]{32}\Z")
RECIPIENT = re.compile(r"age1[0-9a-z]{58}\Z")
ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")


def cmd(args, *, quiet=False):
    p = subprocess.run([str(x) for x in args], stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, check=False)
    if p.returncode:
        # Bank paths and private inputs should not appear in public Actions logs.
        raise RuntimeError(f"{Path(str(args[0])).name} failed ({p.returncode})")
    return p.stdout if not quiet else b""


def gh(*args):
    return cmd(["gh", *args])


def release(tag, release_id):
    if not TAG.fullmatch(tag) or not re.fullmatch(r"[1-9][0-9]{0,18}", release_id):
        raise ValueError("Invalid Studio exchange identifier")
    result = json.loads(gh("api", f"repos/{REPO}/releases/{release_id}"))
    if not result.get("draft") or result.get("tag_name") != tag or str(result.get("id")) != release_id:
        raise ValueError("The temporary release is not the expected draft")
    return result


def assets(tag, release_id):
    release(tag, release_id)
    pages = json.loads(gh("api", "--paginate", "--slurp",
                          f"repos/{REPO}/releases/{release_id}/assets?per_page=100"))
    return {a["name"]: a for page in pages for a in page if a["state"] == "uploaded"}


def upload(tag, release_id, paths):
    release(tag, release_id)
    for path in paths:
        gh("release", "upload", tag, str(path), "--repo", REPO)


def download(tag, release_id, name, directory):
    release(tag, release_id)
    gh("release", "download", tag, "--repo", REPO, "--pattern", name, "--dir", str(directory))
    path = directory / name
    if not path.is_file():
        raise ValueError("Expected exchange asset is missing")
    return path


def split_file(source, prefix, directory):
    result = []
    with source.open("rb") as stream:
        index = 0
        while True:
            first = stream.read(min(PART, 1024 * 1024))
            if not first:
                break
            if index >= MAX_PARTS:
                raise ValueError("Delivery is too large")
            target = directory / f"{prefix}-{index:04d}.age"
            size = len(first)
            with target.open("xb") as out:
                out.write(first)
                while size < PART:
                    data = stream.read(min(1024 * 1024, PART - size))
                    if not data:
                        break
                    out.write(data)
                    size += len(data)
            result.append({"name": target.name, "size": size})
            index += 1
    if not result:
        raise ValueError("Empty encrypted data")
    return result


def join_parts(entries, prefix, downloaded, target):
    if not isinstance(entries, list) or not (1 <= len(entries) <= MAX_PARTS):
        raise ValueError("Invalid transfer inventory")
    with target.open("xb") as out:
        for i, item in enumerate(entries):
            expected = f"{prefix}-{i:04d}.age"
            size = item.get("size")
            if item.get("name") != expected or type(size) is not int or not (0 < size <= PART):
                raise ValueError("Unexpected encrypted part")
            path = downloaded / expected
            if path.stat().st_size != size:
                raise ValueError("Wrong encrypted part size")
            with path.open("rb") as source:
                shutil.copyfileobj(source, out, length=1024 * 1024)
            path.unlink()


def safe_unpack(archive, destination):
    destination.mkdir(mode=0o700)
    with zipfile.ZipFile(archive) as z:
        infos = z.infolist()
        if not infos or len(infos) > 500000:
            raise ValueError("Invalid bank ZIP")
        if sum(i.file_size for i in infos) > shutil.disk_usage(destination).free - 1024 * 1024 * 1024:
            raise ValueError("Not enough disk space for bank")
        seen = {}
        roots = set()
        for i in infos:
            raw = i.filename.rstrip("/")
            parts = raw.split("/")
            if (not raw or any(not part or part in (".", "..") or part.endswith((".", " "))
                               or re.search(r'[<>:"\\|?*\x00-\x1f]', part)
                               or re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", part)
                               for part in parts)):
                raise ValueError("Invalid file path in bank")
            if stat.S_ISLNK(i.external_attr >> 16):
                raise ValueError("Symbolic link in bank ZIP")
            roots.add(parts[0])
            for n in range(1, len(parts) + 1):
                name = "/".join(parts[:n])
                key = unicodedata.normalize("NFC", name).casefold()
                if key in seen and seen[key] != name:
                    raise ValueError("Conflicting bank paths")
                seen[key] = name
            target = destination.joinpath(*parts)
            if i.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(i) as inp, target.open("xb") as out:
                    shutil.copyfileobj(inp, out, length=1024 * 1024)
        if len(roots) != 1 or not ID.fullmatch(next(iter(roots))):
            raise ValueError("Expected one library directory")
        return destination / next(iter(roots))


def verify_pack(pack, source):
    sys.path.insert(0, str(source / "packaging"))
    from library_payload import inspect
    meta = inspect(pack)
    public = source / "packaging/PublisherPublicKey.pem"
    ssl = shutil.which("openssl")
    if not ssl and os.name == "nt":
        candidate = Path(r"C:\Program Files\Git\usr\bin\openssl.exe")
        if candidate.is_file():
            ssl = str(candidate)
    if not ssl:
        raise RuntimeError("OpenSSL unavailable")
    cmd([ssl, "dgst", "-sha256", "-verify", public, "-signature",
         pack / "manifest.sig", pack / "manifest.json"])
    return meta


def receive(args):
    work = args.work
    work.mkdir(parents=True, exist_ok=True)
    identity = work / "identity.txt"
    cmd([args.age_keygen, "-o", identity])
    recipient = cmd([args.age_keygen, "-y", identity]).decode().strip()
    if not RECIPIENT.fullmatch(recipient):
        raise ValueError("Invalid encryption recipient")
    public = work / f"{args.platform}.recipient"
    public.write_text(recipient + "\n", encoding="ascii")
    upload(args.tag, args.release_id, [public])
    deadline = time.monotonic() + 55 * 60
    while time.monotonic() < deadline:
        available = assets(args.tag, args.release_id)
        if "input.ready.json" in available:
            break
        time.sleep(8)
    else:
        raise TimeoutError("Studio did not finish its encrypted upload")
    folder = work / "exchange-in"
    folder.mkdir()
    ready = download(args.tag, args.release_id, "input.ready.json", folder)
    if ready.stat().st_size > 65536:
        raise ValueError("Invalid transfer manifest")
    data = json.loads(ready.read_text(encoding="utf-8"))
    entries = data.get("parts")
    if not isinstance(entries, list) or not (1 <= len(entries) <= MAX_PARTS):
        raise ValueError("Invalid transfer inventory")
    for i, entry in enumerate(entries):
        name = f"input-{i:04d}.age"
        if entry.get("name") != name or name not in available or available[name]["size"] != entry.get("size"):
            raise ValueError("Encrypted asset does not match inventory")
        download(args.tag, args.release_id, name, folder)
    encrypted = work / "input.age"
    join_parts(entries, "input", folder, encrypted)
    archive = work / "input.zip"
    cmd([args.age, "-d", "-i", identity, "-o", archive, encrypted])
    identity.unlink()
    encrypted.unlink()
    pack = safe_unpack(archive, work / "unpacked")
    archive.unlink()
    meta = verify_pack(pack, args.source)
    (work / "pack-path.txt").write_text(str(pack), encoding="utf-8")
    (work / "metadata.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    print("Encrypted transfer authenticated and signed publisher payload verified.")


def send(args):
    if not RECIPIENT.fullmatch(args.recipient):
        raise ValueError("Invalid client recipient")
    result = args.work / "result"
    files = sorted(result.iterdir())
    if not files or any(not f.is_file() or f.is_symlink() for f in files):
        raise ValueError("Missing or invalid installer delivery")
    archive = args.work / "result.zip"
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_STORED, allowZip64=True) as z:
        for file in files:
            z.write(file, file.name)
    encrypted = args.work / "result.age"
    cmd([args.age, "-r", args.recipient, "-o", encrypted, archive])
    archive.unlink()
    outgoing = args.work / "exchange-out"
    outgoing.mkdir()
    entries = split_file(encrypted, args.platform, outgoing)
    encrypted.unlink()
    upload(args.tag, args.release_id, [outgoing / e["name"] for e in entries])
    marker = outgoing / f"{args.platform}.ready.json"
    marker.write_text(json.dumps({"parts": entries}), encoding="utf-8")
    upload(args.tag, args.release_id, [marker])
    print("Encrypted installer delivery uploaded to the temporary draft.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["receive", "send"])
    parser.add_argument("--tag", required=True)
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--platform", required=True, choices=["mac", "windows"])
    parser.add_argument("--recipient", required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--age", required=True)
    parser.add_argument("--age-keygen", required=True)
    args = parser.parse_args()
    if not TAG.fullmatch(args.tag) or not RECIPIENT.fullmatch(args.recipient):
        raise ValueError("Invalid exchange request")
    (receive if args.action == "receive" else send)(args)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Avoid echoing arbitrary bank paths, library names or private sample metadata.
        print(f"Studio delivery failed: {type(error).__name__}", file=sys.stderr)
        if isinstance(error, (RuntimeError, TimeoutError)):
            print(str(error), file=sys.stderr)
        sys.exit(1)
