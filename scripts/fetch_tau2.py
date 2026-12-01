"""Download the pinned tau2-bench files listed in third_party/MANIFEST.txt.

Each file is fetched from raw.githubusercontent.com at the pinned commit and
checked against its sha256. Files that are already present and match are not
downloaded again. Standard library only.

    python scripts/fetch_tau2.py [--dest third_party/tau2-bench]
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO = "sierra-research/tau2-bench"
ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "third_party" / "MANIFEST.txt"


def read_manifest(path: Path) -> tuple[str, list[tuple[str, str, int]]]:
    commit = None
    entries = []
    for line in path.read_text().splitlines():
        if line.startswith("# commit:"):
            commit = line.split(":", 1)[1].strip()
        if not line.strip() or line.startswith("#"):
            continue
        sha, rel, size = line.split()
        entries.append((sha, rel, int(size)))
    if commit is None:
        raise SystemExit("manifest has no '# commit:' line")
    return commit, entries


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url: str, out: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "graderaudit-fetch"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r, out.open("wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
    except urllib.error.URLError as e:
        # Some Python builds (e.g. python.org on macOS) ship without CA certs.
        # The sha256 check below protects integrity either way.
        if not shutil.which("curl"):
            raise
        print(f"  urllib failed ({e.reason}); retrying with curl", file=sys.stderr)
        subprocess.run(["curl", "-fsSL", "-o", str(out), url], check=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dest", default=str(ROOT / "third_party" / "tau2-bench"))
    args = ap.parse_args(argv)
    commit, entries = read_manifest(MANIFEST)
    dest = Path(args.dest)
    for sha, rel, size in entries:
        out = dest / rel
        if out.exists() and sha256(out) == sha:
            continue
        url = f"https://raw.githubusercontent.com/{REPO}/{commit}/{rel}"
        out.parent.mkdir(parents=True, exist_ok=True)
        print(f"fetch {rel} ({size:,} bytes)", file=sys.stderr)
        tmp = out.with_suffix(out.suffix + ".part")
        download(url, tmp)
        got = sha256(tmp)
        if got != sha:
            tmp.unlink()
            raise SystemExit(f"sha256 mismatch for {rel}: got {got}, want {sha}")
        tmp.replace(out)
    print(f"tau2-bench files at {commit[:12]} ready in {dest}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
