"""Download the real-world schemas listed in sources.json into tests/corpus/schemas/.

The schemas are not part of this repository: each one is fetched at a fixed commit
and checked against its SHA-256. Run it before `pytest tests/test_corpus.py`.
"""

from __future__ import annotations

import hashlib
import json
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent


def main() -> int:
    target = HERE / "schemas"
    target.mkdir(exist_ok=True)
    failed = 0
    for source in json.loads((HERE / "sources.json").read_text()):
        path = target / source["name"]
        if not path.is_file():
            request = urllib.request.Request(source["url"], headers={"User-Agent": "corpus-fetch"})
            with urllib.request.urlopen(request, timeout=60) as response:
                path.write_bytes(response.read())
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != source["sha256"]:
            print(f"{path.name}: SHA-256 is {digest}, expected {source['sha256']}", file=sys.stderr)
            path.unlink()
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
