"""Fetch the exact public release artifacts used by the integration tests."""
import hashlib
import json
import tempfile
from pathlib import Path
from urllib.request import urlopen

root = Path(__file__).parent / "fixtures"
for item in json.loads((root / "provenance.json").read_text()):
    dest = root / item["file"]
    if dest.is_file() and hashlib.sha256(dest.read_bytes()).hexdigest() == item["sha256"]:
        continue
    with urlopen(item["url"], timeout=30) as response:
        data = response.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024 or hashlib.sha256(data).hexdigest() != item["sha256"]:
        raise SystemExit(f"fixture hash or size mismatch: {dest.name}")
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as temp:
        temp.write(data)
    Path(temp.name).replace(dest)
