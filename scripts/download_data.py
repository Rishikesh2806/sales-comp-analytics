"""Download the public Maven Analytics "CRM Sales Opportunities" dataset and verify it.

The raw files are not committed to git; this script fetches them and checks each
CSV against a pinned sha256 so the analysis always runs on the same data.
"""

from __future__ import annotations

import hashlib
import io
import sys
import urllib.request
import zipfile

from qca.config import DATASET_URL, RAW_DIR, RAW_SHA256


def main() -> int:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {DATASET_URL}")
    with urllib.request.urlopen(DATASET_URL, timeout=60) as resp:
        blob = resp.read()
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        for name in RAW_SHA256:
            data = zf.read(name)
            digest = hashlib.sha256(data).hexdigest()
            if digest != RAW_SHA256[name]:
                print(f"ERROR: {name} sha256 {digest} does not match the pinned hash", file=sys.stderr)
                return 1
            (RAW_DIR / name).write_bytes(data)
            print(f"  ok {name} ({len(data):,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
