"""Fetch unchanged PyPI release metadata and verify the recorded SHA-256."""
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen

FILES = {
    ("torch", "2.2.2"): "817480dedfb8638b5259feb9e6eacbbf6aa3671b97d2103937af515918e026b5",
    ("torch", "2.3.0"): "28788c340c3718f89422efa5fec3b9de0b265613b7c3d2d1250faf7251bfb07b",
    ("requests", "2.32.0"): "fcccf28f4c3ed07163d6df63bcdd823df8d9da2c953edd6496a4e43d93d9d716",
    ("requests", "2.32.2"): "24359b7e664875fd9cf2160b3614aa965094238d1fa94bee1ac8f1d7d5cfb890",
}

if __name__ == "__main__":
    fixtures = Path(__file__).parent / "fixtures"
    fixtures.mkdir(exist_ok=True)
    for (project, version), checksum in FILES.items():
        with urlopen(f"https://pypi.org/pypi/{project}/{version}/json", timeout=30) as response:
            body = response.read(1024 * 1024)
        if sha256(body).hexdigest() != checksum:
            raise SystemExit(f"{project} {version}: PyPI response differs from the pinned fixture")
        (fixtures / f"{project}-{version}.json").write_bytes(body)
