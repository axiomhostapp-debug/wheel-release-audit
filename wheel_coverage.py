"""Check whether a PyPI release dropped wheels for an explicit deployment target."""
import argparse
import json
import sys
from pathlib import Path

from packaging.specifiers import SpecifierSet
from packaging.tags import parse_tag
from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging.version import Version

from wheel_audit import target_version

MAX_BYTES = 16 * 1024 * 1024


def load_release(path):
    with path.open("rb") as f:
        raw = f.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("release JSON exceeds 16 MiB")
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("info"), dict):
        raise ValueError("expected a PyPI version JSON object")
    info = data["info"]
    if not isinstance(info.get("name"), str) or not isinstance(info.get("version"), str):
        raise ValueError("missing or invalid release name/version")
    name = canonicalize_name(info["name"], validate=True)
    version = Version(info["version"])
    files = data.get("urls")
    if not isinstance(files, list):
        raise ValueError("missing release file list (urls)")
    wheels = {}
    for entry in files:
        if not isinstance(entry, dict):
            raise ValueError("invalid release file entry")
        filename = entry["filename"]
        if not isinstance(filename, str) or not filename or "/" in filename or chr(92) in filename:
            raise ValueError("invalid release filename")
        package_type = entry["packagetype"]
        if not isinstance(package_type, str):
            raise ValueError(f"invalid package type for {filename}")
        is_wheel = package_type == "bdist_wheel"
        if is_wheel != filename.endswith(".whl"):
            raise ValueError(f"inconsistent wheel type for {filename}")
        if not is_wheel:
            continue
        if filename in wheels:
            raise ValueError(f"duplicate wheel filename: {filename}")
        wheel_name, wheel_version, _, tags = parse_wheel_filename(filename)
        if wheel_name != name or wheel_version != version:
            raise ValueError(f"wheel does not belong to this release: {filename}")
        yanked = entry["yanked"]
        requires_python = entry["requires_python"]
        if not isinstance(yanked, bool):
            raise ValueError(f"invalid yank flag for {filename}")
        if requires_python is not None and not isinstance(requires_python, str):
            raise ValueError(f"invalid Requires-Python for {filename}")
        spec = SpecifierSet(requires_python or "")
        wheels[filename] = (tags, yanked, spec)
    return name, version, wheels


def coverage(release, python, accepted):
    _, version, wheels = release
    eligible, excluded = [], {}
    for name, (tags, yanked, spec) in sorted(wheels.items()):
        if tags.isdisjoint(accepted):
            continue
        reasons = []
        if yanked:
            reasons.append("yanked")
        if python not in spec:
            reasons.append("requires-python")
        if reasons:
            excluded[name] = reasons
        else:
            eligible.append(name)
    return {"version": str(version), "eligible": eligible, "excluded": excluded}


def accepted_tag(value):
    # Explicit tags only; do not guess the target from this machine.
    if not value.isascii() or not value.replace("_", "").replace("-", "").isalnum():
        raise argparse.ArgumentTypeError("expected an uncompressed wheel tag, e.g. cp311-none-macosx_10_9_x86_64")
    try:
        if any(not part for part in value.split("-")):
            raise ValueError
        return next(iter(parse_tag(value)))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected interpreter-abi-platform") from exc


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path, help="older PyPI version JSON")
    parser.add_argument("after", type=Path, help="newer PyPI version JSON")
    parser.add_argument("--python", required=True, type=target_version, help="exact target Python version")
    parser.add_argument("--tag", required=True, action="append", type=accepted_tag,
                        help="accepted wheel tag for the same target; repeat as needed")
    parser.add_argument("--fail-on-loss", action="store_true", help="return 3 if the newer release loses all matching wheels")
    args = parser.parse_args(argv)
    accepted = set(args.tag)
    try:
        before, after = load_release(args.before), load_release(args.after)
        if before[0] != after[0] or before[1] >= after[1]:
            raise ValueError("expected two versions of the same project in ascending order")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"wheel-coverage: {exc}", file=sys.stderr)
        return 2

    old = coverage(before, args.python, accepted)
    new = coverage(after, args.python, accepted)
    status = {(True, True): "retained", (True, False): "lost",
              (False, True): "gained", (False, False): "unavailable"}[
        bool(old["eligible"]), bool(new["eligible"])
    ]
    print(json.dumps({"project": before[0], "python": str(args.python),
                      "accepted_tags": sorted(map(str, accepted)), "status": status,
                      "before": old, "after": new}, indent=2))
    return 3 if args.fail_on_loss and status == "lost" else 0


if __name__ == "__main__":
    sys.exit(main())
