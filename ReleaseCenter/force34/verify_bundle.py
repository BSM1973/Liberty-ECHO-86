"""Strict package/installed bundle integrity check."""
import hashlib
import pathlib
import sys
import stat

def inventory(root):
    assert root.is_dir(), f"Missing bundle {root}"
    result = {}
    for p in root.rglob("*"):
        rel = str(p.relative_to(root))
        assert not p.is_symlink(), f"Unexpected symlink {p}"
        mode = p.stat().st_mode
        if p.is_dir():
            assert mode & 0o005 == 0o005, f"Unreadable directory {p}"
            result[rel] = ("dir",)
        else:
            assert p.is_file(), f"Non-regular file {p}"
            assert mode & stat.S_IROTH, f"Unreadable signed resource {p}"
            result[rel] = ("file", hashlib.sha256(p.read_bytes()).hexdigest(), bool(mode & 0o111))
    assert "Contents/_CodeSignature/CodeResources" in result, f"Missing signature resources {root}"
    return result

if __name__ == "__main__":
    a, b = map(pathlib.Path, sys.argv[1:])
    x, y = inventory(a), inventory(b)
    missing, extra = sorted(x.keys()-y.keys()), sorted(y.keys()-x.keys())
    changed = sorted(k for k in x.keys() & y.keys() if x[k] != y[k])
    if missing or extra or changed:
        raise SystemExit(f"{b}: missing={missing}, extra={extra}, changed={changed}")
    print(f"Verified {b}: {len(x)} signed bundle entries")


