"""Compare the declared installation metadata of two Python wheels."""
import argparse
import configparser
import hashlib
import json
import re
import sys
from collections import Counter
from email import policy
from email.parser import BytesParser
from pathlib import Path
from stat import S_IFMT, S_IFREG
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


def license_metadata(msg, entry, entries, metadata_version):
    metadata_version = Version(metadata_version)
    expression = one(msg, "License-Expression")
    declared = sorted({str(v).strip() for v in msg.get_all("License-File", [])})
    files = {}
    if metadata_version >= Version("2.4"):
        names = Counter(e.filename for e in entries)
        plain_names = {
            e.filename for e in entries
            if not e.is_dir() and S_IFMT(e.external_attr >> 16) in (0, S_IFREG)
        }
        prefix = entry.filename.rsplit("/", 1)[0] + "/licenses/"
        for path in declared:
            if ("\\" in path or any(ord(c) < 32 or ord(c) == 127 for c in path)
                    or re.match(r"^[A-Za-z]:", path)
                    or any(p in ("", ".", "..") for p in path.split("/"))):
                raise ValueError("invalid relative License-File path")
            target = prefix + path
            if names[target] > 1:
                files[path] = "duplicate"
            elif target in plain_names:
                files[path] = "present"
            elif names[target]:
                files[path] = "not-a-regular-file"
            else:
                files[path] = "missing"
    else:
        # Older metadata did not specify the current wheel placement rule.
        files = dict.fromkeys(declared, "legacy-location-not-checked")
    return {
        "metadata_version": str(metadata_version),
        "expression": expression,
        "legacy_license_field_present": bool(msg.get_all("License")),
        "legacy_classifiers": sorted({str(v).strip() for v in msg.get_all("Classifier", [])
                                       if str(v).startswith("License ::")}),
        "declared_files": files,
    }


def console_entries(wheel, entries, metadata):
    path = metadata.filename.rsplit("/", 1)[0] + "/entry_points.txt"
    matches = [e for e in entries if e.filename == path]
    if not matches:
        return {"status": "no-entry-points-file", "scripts": {}}
    if len(matches) != 1:
        raise ValueError("duplicate entry_points.txt")
    entry = matches[0]
    if S_IFMT(entry.external_attr >> 16) not in (0, S_IFREG):
        raise ValueError("entry_points.txt must be a regular file")
    if entry.file_size > MAX_METADATA:
        raise ValueError("entry_points.txt exceeds the 2 MiB limit")
    with wheel.open(entry) as stream:
        raw = stream.read(MAX_METADATA + 1)
    if len(raw) > MAX_METADATA:
        raise ValueError("entry_points.txt exceeds the 2 MiB limit")
    parser = configparser.ConfigParser(
        interpolation=None, delimiters=("=",), empty_lines_in_values=False,
    )
    parser.optionxform = str  # The packaging specification makes names case-sensitive.
    try:
        parser.read_string(raw.decode("utf-8"))
    except (UnicodeError, configparser.Error) as exc:
        raise ValueError("malformed entry_points.txt") from exc
    if parser.defaults():
        raise ValueError("entry_points.txt must not define defaults")
    scripts = {}
    section = parser["console_scripts"] if parser.has_section("console_scripts") else {}
    for name, target in section.items():
        value = target.strip()
        if not value or any(ord(ch) < 32 or ord(ch) == 127 for ch in name + value):
            raise ValueError("invalid console_scripts declaration")
        scripts[name] = value
    return {"status": "parsed", "scripts": dict(sorted(scripts.items()))}


def read(path, include_licenses=False, include_scripts=False):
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
            if include_scripts:
                commands = console_entries(wheel, entries, entry)
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    if msg.defects:
        raise ValueError("malformed metadata headers")
    metadata_version = one(msg, "Metadata-Version", True)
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
    result = {
        "file": path.name, "sha256": sha, "name": name, "version": str(version),
        "build": list(build), "requires_python": requires_python,
        "tags": sorted(map(str, tags)),
        "extras": sorted({canonicalize_name(str(e).strip()) for e in msg.get_all("Provides-Extra", [])}),
        "dependencies": {k: sorted(v) for k, v in sorted(deps.items())},
    }

    if include_licenses:
        result["license"] = license_metadata(msg, entry, entries, metadata_version)
    if include_scripts:
        result["console_scripts"] = commands
    return result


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
        "before": {k: v for k, v in before.items() if k not in ("dependencies", "license", "console_scripts")},
        "after": {k: v for k, v in after.items() if k not in ("dependencies", "license", "console_scripts")},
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


def license_scope(before, after):
    old, new = before["license"], after["license"]
    return {
        "before": old, "after": new,
        "expression_changed": old["expression"] != new["expression"],
        "legacy_license_field_presence_changed": (
            old["legacy_license_field_present"] != new["legacy_license_field_present"]
        ),
        "legacy_classifier_changes": delta(old["legacy_classifiers"], new["legacy_classifiers"]),
        "declared_file_changes": delta(old["declared_files"], new["declared_files"]),
    }


def console_scope(before, after):
    old, new = before["console_scripts"], after["console_scripts"]
    a, b = old["scripts"], new["scripts"]
    return {"before": old, "after": new,
            "added": {k: b[k] for k in sorted(b.keys() - a.keys())},
            "removed": {k: a[k] for k in sorted(a.keys() - b.keys())},
            "retargeted": {k: {"before": a[k], "after": b[k]} for k in sorted(a.keys() & b.keys())
                           if a[k] != b[k]}}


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
        lines.append("No differences in the installation metadata." if "license_metadata" in report or "console_scripts" in report
                     else "No differences in the tracked metadata.")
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
    if "license_metadata" in report:
        scope = report["license_metadata"]
        lines.append("License metadata as declared (not a license determination):")
        for side in ("before", "after"):
            info = scope[side]
            expression = (json.dumps(info["expression"]) if info["expression"] is not None
                          else "(not declared)")
            legacy = "yes" if info["legacy_license_field_present"] else "no"
            lines.append(f"  {side} (metadata {info['metadata_version']}): {expression}")
            lines.append(f"    Legacy License field present: {legacy}")
            for classifier in info["legacy_classifiers"]:
                lines.append(f"    {json.dumps(classifier)}")
            for path, status in info["declared_files"].items():
                lines.append(f"    {json.dumps(path)}: {status}")
    if "console_scripts" in report:
        scope = report["console_scripts"]
        lines.append("Console scripts declared in entry_points.txt:")
        for side in ("before", "after"):
            lines.append(f"  {side}: {scope[side]['status']}")
        if not any(scope[k] for k in ("added", "removed", "retargeted")):
            lines.append("  No declared command changes.")
        for key, symbol in [("removed", "-"), ("added", "+")]:
            for name, target in scope[key].items():
                lines.append(f"  {symbol} {json.dumps(name)} = {json.dumps(target)}")
        for name, targets in scope["retargeted"].items():
            lines.append(f"  ~ {json.dumps(name)}: {json.dumps(targets['before'])} -> "
                         f"{json.dumps(targets['after'])}")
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
    p.add_argument("--license-metadata", action="store_true",
                   help="also report license declarations and declared file placement")
    p.add_argument("--console-scripts", action="store_true",
                   help="compare commands declared in wheel entry_points.txt")
    p.add_argument("--fail-on-console-change", action="store_true",
                   help="return 3 if a declared console command is added, removed, or retargeted")
    args = p.parse_args(argv)
    include_scripts = args.console_scripts or args.fail_on_console_change
    if args.extra and not args.active_deps:
        p.error("--extra requires --active-deps")
    if args.require_target_python and args.target_python is None:
        p.error("--require-target-python requires --target-python")
    try:
        before = read(args.before, args.license_metadata, include_scripts)
        after = read(args.after, args.license_metadata, include_scripts)
        report = compare(before, after)
        if include_scripts:
            report["console_scripts"] = console_scope(before, after)
        if args.license_metadata:
            report["license_metadata"] = license_scope(before, after)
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
    console_failed = args.fail_on_console_change and any(
        report["console_scripts"][k] for k in ("added", "removed", "retargeted"))
    return 3 if policy_failed or console_failed or (args.fail_on_change and changed) else 0


if __name__ == "__main__":
    raise SystemExit(main())
