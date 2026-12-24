"""Verify frozen release inventories; optionally compare with current PyPI metadata.

The default is offline. Live comparison never overwrites a fixture.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from urllib.request import urlopen

ROOT = Path(__file__).parent / "fixtures"
MAX_BYTES = 16 * 1024 * 1024
EXPECTED = {
    "torch-2.2.2.json", "torch-2.3.0.json",
    "requests-2.32.0.json", "requests-2.32.2.json",
    "pyarrow-25.0.1.json", "pyarrow-26.0.1.json", "pyarrow-27.0.0.json",
}


def project(data):
    """Retain release identity and every file occurrence, including non-wheels."""
    info = data["info"]
    fields = ("filename", "packagetype")
    entries = []
    for entry in data["urls"]:
        item = {field: entry[field] for field in fields}
        if item["packagetype"] == "bdist_wheel":
            item.update(requires_python=entry["requires_python"], yanked=entry["yanked"])
        entries.append(item)
    return {
        "info": {"name": info["name"], "version": info["version"]},
        "urls": sorted(entries, key=lambda entry: entry["filename"]),
    }


def verify(root=ROOT):
    manifest = json.loads((root / "inventory-provenance.json").read_text())
    if set(manifest) != EXPECTED:
        raise ValueError("inventory manifest must identify all seven fixtures")
    for name, entry in sorted(manifest.items()):
        body = (root / name).read_bytes()
        if sha256(body).hexdigest() != entry["projection_sha256"]:
            raise ValueError(f"{name}: frozen fixture hash mismatch")
        data = json.loads(body)
        info = data["info"]
        if (name != f'{info["name"]}-{info["version"]}.json'
                or entry["source"] != f'https://pypi.org/pypi/{info["name"]}/{info["version"]}/json'
                or len(data["urls"]) != entry["file_entries"]
                or project(data) != data):
            raise ValueError(f"{name}: inconsistent fixture provenance")
    return manifest


def compare_live(root, manifest):
    changed = []
    for name, entry in sorted(manifest.items()):
        with urlopen(entry["source"], timeout=30) as response:
            raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError(f"{name}: live JSON exceeds 16 MiB")
        frozen = json.loads((root / name).read_bytes())
        if project(json.loads(raw)) != frozen:
            changed.append(name)
            print(f"{name}: coverage-relevant metadata changed")
        elif sha256(raw).hexdigest() != entry["source_sha256"]:
            print(f"{name}: raw response changed; projected metadata still matches")
        else:
            print(f"{name}: raw response and projected metadata match")
    return changed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare-live", action="store_true",
                        help="compare with current PyPI metadata, without changing fixtures")
    args = parser.parse_args(argv)
    try:
        manifest = verify()
        print(f"Verified {len(manifest)} frozen inventories")
        if args.compare_live and compare_live(ROOT, manifest):
            return 3
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"inventory verification: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
