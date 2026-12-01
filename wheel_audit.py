"""Compare the declared installation metadata of two Python wheels."""
import argparse
import hashlib
import json
import re
import sys
from email import policy
from email.parser import BytesParser
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from packaging.markers import UndefinedComparison, default_environment
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging.version import Version

MAX_METADATA = 2 * 1024 * 1024
MAX_WHEEL = 512 * 1024 * 1024
MAX_ENTRIES = 100_000


def digest(stream):
    h = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        h.update(block)
    return h.hexdigest()


def one(msg, key, required=False):
    values = msg.get_all(key, [])
    if len(values) > 1 or (required and not values):
        raise ValueError(f"expected exactly one {key}" if required else f"duplicate {key}")
    if not values:
        return None
    value = str(values[0]).strip()
    if not value:
        raise ValueError(f"empty {key}")
    return value


def read(path):
    name, version, build, tags = parse_wheel_filename(path.name)
    with path.open("rb") as stream:
        if stream.seek(0, 2) > MAX_WHEEL:
            raise ValueError("wheel exceeds the 512 MiB limit")
        stream.seek(0)
        sha = digest(stream)
        stream.seek(0)
        with ZipFile(stream) as wheel:
            entries = wheel.infolist()
            if len(entries) > MAX_ENTRIES:
                raise ValueError("wheel exceeds the entry-count limit")
            candidates = [e for e in entries if len(e.filename.split("/")) == 2
                          and e.filename.split("/")[0].endswith(".dist-info")
                          and e.filename.split("/")[1] == "METADATA"]
            if len(candidates) != 1:
                raise ValueError("expected one top-level .dist-info/METADATA")
            entry = candidates[0]
            if entry.file_size > MAX_METADATA:
                raise ValueError("METADATA exceeds the 2 MiB limit")
            dirname = entry.filename.split("/")[0][:-10]
            parts = dirname.rsplit("-", 1)
            if len(parts) != 2 or canonicalize_name(parts[0]) != name or Version(parts[1]) != version:
                raise ValueError(".dist-info directory does not match wheel filename")
            with wheel.open(entry) as mf:
                raw = mf.read(MAX_METADATA + 1)
            if len(raw) > MAX_METADATA:
                raise ValueError("METADATA exceeds the 2 MiB limit")
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    if msg.defects:
        raise ValueError("malformed metadata headers")
    one(msg, "Metadata-Version", True)
    if canonicalize_name(one(msg, "Name", True)) != name or Version(one(msg, "Version", True)) != version:
        raise ValueError("metadata identity does not match wheel filename")
    raw_python = one(msg, "Requires-Python")
    requires_python = str(SpecifierSet(raw_python)) if raw_python is not None else None
    deps = {}
    for line in msg.get_all("Requires-Dist", []):
        req = Requirement(str(line))
        dependency = canonicalize_name(req.name)
        extras = sorted({canonicalize_name(e) for e in req.extras})
        suffix = "[" + ",".join(extras) + "]" if extras else ""
        constraint = (f" @ {req.url}" if req.url else str(req.specifier))
        marker = f" ; {req.marker}" if req.marker else ""
        deps.setdefault(dependency, set()).add(dependency + suffix + constraint + marker)
    return {
        "file": path.name, "sha256": sha, "name": name, "version": str(version),
        "build": list(build), "requires_python": requires_python,
        "tags": sorted(map(str, tags)),
        "extras": sorted({canonicalize_name(str(e).strip()) for e in msg.get_all("Provides-Extra", [])}),
        "dependencies": {k: sorted(v) for k, v in sorted(deps.items())},
    }


def delta(before, after):
    return {"removed": sorted(set(before) - set(after)), "added": sorted(set(after) - set(before))}


def compare(before, after):
    if before["name"] != after["name"]:
        raise ValueError("wheels must be releases of the same project")
    old, new = before["dependencies"], after["dependencies"]
    changed = {k: delta(old.get(k, []), new.get(k, [])) for k in sorted(old.keys() | new.keys())
               if old.get(k) != new.get(k)}
    return {
        "schema_version": 1,
        "before": {k: v for k, v in before.items() if k != "dependencies"},
        "after": {k: v for k, v in after.items() if k != "dependencies"},
        "requires_python_changed": before["requires_python"] != after["requires_python"],
        "tag_changes": delta(before["tags"], after["tags"]),
        "extra_changes": delta(before["extras"], after["extras"]),
        "dependency_changes": changed,
    }


def target_version(value):
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", value):
        raise argparse.ArgumentTypeError("use an exact stable version, e.g. 3.9.21")
    try:
        return Version(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("invalid target Python version") from exc


def python_policy(version, report):
    def status(which):
        declaration = report[which]["requires_python"]
        if declaration is None:
            return "not-declared"
        return "allowed" if version in SpecifierSet(declaration) else "excluded"

    return {"version": str(version), "before": status("before"), "after": status("after")}


def extra_name(value):
    try:
        return canonicalize_name(value, validate=True)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("invalid extra name") from exc


def applicable_dependencies(wheel, extras, environment):
    missing = sorted(extras - set(wheel["extras"]))
    # A requested extra adds its requirements to the base install.
    contexts = ["", *sorted(extras - set(missing))]
    active = set()
    for declarations in wheel["dependencies"].values():
        for declaration in declarations:
            req = Requirement(declaration)
            if req.marker is None or any(
                req.marker.evaluate({**environment, "extra": extra}) for extra in contexts
            ):
                req.marker = None
                active.add(str(req))
    return sorted(active), missing


def dependency_scope(before, after, extras):
    environment = default_environment()
    old, missing_old = applicable_dependencies(before, extras, environment)
    new, missing_new = applicable_dependencies(after, extras, environment)
    return {
        "environment": environment,
        "requested_extras": sorted(extras),
        "before": {"requirements": old, "missing_extras": missing_old},
        "after": {"requirements": new, "missing_extras": missing_new},
        "changes": delta(old, new),
    }


def show(report):
    b, a = report["before"], report["after"]
    lines = [
        f"{a['name']} {b['version']} -> {a['version']}",
        f"Before SHA-256: {b['sha256']}",
        f"After  SHA-256: {a['sha256']}",
    ]
    if report["requires_python_changed"]:
        lines.append(f"Requires-Python: {b['requires_python'] or '(not declared)'} -> "
                     f"{a['requires_python'] or '(not declared)'}")
    for title, change in [("Wheel tags", report["tag_changes"]), ("Extras", report["extra_changes"]),
                          *report["dependency_changes"].items()]:
        if any(change.values()):
            lines.append(f"{title}:")
            for key, symbol in [("removed", "-"), ("added", "+")]:
                lines.extend(f"  {symbol} {value}" for value in change[key])
    if len(lines) == 3:
        lines.append("No differences in the tracked metadata.")
    if "python_target" in report:
        t = report["python_target"]
        lines.append(f"Python {t['version']} (Requires-Python only): {t['before']} -> {t['after']}")
    if "active_dependencies" in report:
        scope = report["active_dependencies"]
        env = scope["environment"]
        requested = ", ".join(scope["requested_extras"]) or "(none)"
        lines.append(f"Applicable requirements on this interpreter "
                     f"({env['implementation_name']} {env['python_full_version']}, "
                     f"{env['sys_platform']}/{env['platform_machine']}); extras: {requested}")
        for side in ("before", "after"):
            if scope[side]["missing_extras"]:
                lines.append(f"  Extras not declared {side}: " + ", ".join(scope[side]["missing_extras"]))
        if not any(scope["changes"].values()):
            lines.append("  No applicable requirement changes.")
        for key, symbol in [("removed", "-"), ("added", "+")]:
            lines.extend(f"  {symbol} {value}" for value in scope["changes"][key])
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("before", type=Path)
    p.add_argument("after", type=Path)
    p.add_argument("--format", choices=["text", "json"], default="text")
    p.add_argument("--fail-on-change", action="store_true",
                   help="return 3 on any tracked metadata difference")
    p.add_argument("--target-python", type=target_version, metavar="X.Y.Z",
                   help="evaluate Requires-Python for an exact stable version")
    p.add_argument("--require-target-python", action="store_true",
                   help="return 3 unless the candidate explicitly allows the target")
    p.add_argument("--active-deps", action="store_true",
                   help="also compare requirements applicable on the running interpreter")
    p.add_argument("--extra", action="append", type=extra_name, default=[],
                   help="include a named extra in --active-deps (repeatable)")
    args = p.parse_args(argv)
    if args.extra and not args.active_deps:
        p.error("--extra requires --active-deps")
    if args.require_target_python and args.target_python is None:
        p.error("--require-target-python requires --target-python")
    try:
        before, after = read(args.before), read(args.after)
        report = compare(before, after)
        if args.active_deps:
            report["active_dependencies"] = dependency_scope(before, after, set(args.extra))
        if args.target_python is not None:
            report["python_target"] = python_policy(args.target_python, report)
    except (OSError, ValueError, BadZipFile, NotImplementedError, RuntimeError, UndefinedComparison) as exc:
        print(f"wheel-audit: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, ensure_ascii=True) if args.format == "json" else show(report))
    changed = report["requires_python_changed"] or report["dependency_changes"] or any(
        report[k][d] for k in ("tag_changes", "extra_changes") for d in ("added", "removed"))
    policy_failed = args.require_target_python and report["python_target"]["after"] != "allowed"
    return 3 if policy_failed or (args.fail_on_change and changed) else 0


if __name__ == "__main__":
    raise SystemExit(main())
