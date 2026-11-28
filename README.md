# Wheel Release Audit

Check what changed in a Python package's installation metadata before approving an upgrade. Give it two local wheels from the same project. It reads the archives without extracting them, installing the packages, or importing their code.

## Run it

Python 3.10 or newer is required. From this checkout:

```sh
python -m pip install .
python tests/fetch_wheels.py
wheel-audit tests/fixtures/click-8.1.7-py3-none-any.whl tests/fixtures/click-8.2.1-py3-none-any.whl
```

The Click comparison reports that the declared Python minimum changed from 3.7 to 3.10 and that the conditional `importlib-metadata` requirement disappeared. The Requests comparison (2.31.0 to 2.32.4) reports a Python minimum increase from 3.7 to 3.8, with no change to the declared dependency lines.

For scripts, use `--format json`; reports have a top-level `schema_version`. Add `--fail-on-change` to return exit code 3 for any tracked change. By default a successful comparison returns 0, even when it finds changes. Unreadable or invalid inputs return 2 and an error on stderr.

## What it compares

- `Requires-Python`, wheel compatibility tags, and advertised extras.
- Added and removed dependency declarations, grouped by normalized package name. Version specifiers, requested extras, direct references and environment markers remain visible.
- SHA-256 for each input, so the report can be tied back to the exact wheels.

Compare matching platform and Python builds when reviewing releases. Comparing different builds of the same version is allowed. Reordered declarations and duplicate lines do not create changes. This tool compares declarations; it does not solve dependencies, prove equivalent marker expressions, verify signatures, inspect source changes, or predict runtime compatibility. A clean report does not mean updating is safe. It only supports wheels; no source distributions.

## Reproduce the checks

```sh
python tests/fetch_wheels.py
python -m unittest discover -s tests -v
```

The [fixture manifest](tests/fixtures/provenance.json) pins the SHA-256 hashes and PyPI file URLs of four published wheels. No upstream binaries are bundled. After downloading, the tests and CLI run offline. The actual wheel formats are described in the [Python Packaging User Guide](https://packaging.python.org/en/latest/specifications/binary-distribution-format/).
