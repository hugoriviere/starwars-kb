"""Download the prebuilt knowledge base and dense index (GitHub Release) instead of rebuilding them (~6 h).

    python scripts/download_data.py

Extracts data/processed/kb.sqlite and data/processed/dense/canon/*.npz at the repository root.
Source data: Wookieepedia (CC BY-SA 3.0), https://starwars.fandom.com.
"""
from __future__ import annotations

import hashlib
import sys
import urllib.request
import zipfile
from pathlib import Path

URL = "https://github.com/hugoriviere/starwars-kb/releases/download/data-v1/swkb-data.zip"
SHA256 = "0c8867b7aa9ad84ba27122cbaa3716a6d6a84e529396462b42bb7b18c3fb32d8"
ROOT = Path(__file__).resolve().parent.parent
ZIP = ROOT / "data" / "swkb-data.zip"


def progress(blocks: int, block_size: int, total: int) -> None:
    if total > 0:
        done = min(blocks * block_size, total)
        sys.stdout.write(f"\r{done / 1e6:7.1f} / {total / 1e6:.1f} MB")
        sys.stdout.flush()


def main() -> None:
    if (ROOT / "data" / "processed" / "kb.sqlite").exists():
        print("data/processed/kb.sqlite already exists: nothing to do.")
        return
    ZIP.parent.mkdir(parents=True, exist_ok=True)
    if not ZIP.exists():
        print(f"Downloading {URL}")
        urllib.request.urlretrieve(URL, ZIP, progress)
        print()
    h = hashlib.sha256()
    with ZIP.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    if h.hexdigest() != SHA256:
        ZIP.unlink()
        sys.exit("Checksum mismatch: the download is corrupted, run the script again.")
    with zipfile.ZipFile(ZIP) as z:
        z.extractall(ROOT)
    ZIP.unlink()
    print("OK: data/processed/kb.sqlite and data/processed/dense/canon/ are ready.")


if __name__ == "__main__":
    main()
