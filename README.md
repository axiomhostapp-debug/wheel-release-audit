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

## Check a wheel before switching Python builds

A Python version check alone will not tell you whether a binary wheel targets regular or free-threaded CPython. Compare the exact wheels your build installs, even if the package version is the same. After fetching the fixtures above, try these two [MarkupSafe 3.0.2 files](https://pypi.org/project/MarkupSafe/3.0.2/#files):

```sh
wheel-audit \
  tests/fixtures/MarkupSafe-3.0.2-cp313-cp313-manylinux_2_17_x86_64.manylinux2014_x86_64.whl \
  tests/fixtures/MarkupSafe-3.0.2-cp313-cp313t-manylinux_2_17_x86_64.manylinux2014_x86_64.whl \
  --format json --fail-on-change
```

Both declare Python 3.9 or newer and no dependencies. The report still exits with code 3: both Linux tags switch from the `cp313` ABI to `cp313t`. That tells you which artifact changed, not whether your whole application works in free-threaded mode.

## Gate an upgrade against a deployed Python version

If your operations scripts still run on Python 3.9.21, check the candidate wheel
against that exact version without installing it or running a Python 3.9 job:

```sh
wheel-audit tests/fixtures/boto3-1.42.97-py3-none-any.whl \
  tests/fixtures/boto3-1.43.0-py3-none-any.whl \
  --target-python 3.9.21 --require-target-python
```

Boto3 1.42.97 declares Python 3.9 or later. Boto3 1.43.0 raises that to
3.10, so this command exits 3. Changing the target to 3.10.0 passes the
Python policy, even though the dependency declarations also change.

Use a stable `major.minor.patch` value. `--target-python` alone adds the
before and after results to the report and does not change the exit status.
With `--require-target-python`, a candidate that excludes the target or
does not declare `Requires-Python` exits 3. This is intentionally stricter
than pip when the field is missing. In JSON, requested results appear under
`python_target` as `version`, `before`, and `after`. If you also set
`--fail-on-change`, either gate can fail. This checks the publisher's
[Python version declaration](https://packaging.python.org/en/latest/specifications/core-metadata/#requires-python)
only, not wheel tags, dependencies, or runtime compatibility.

## See which direct requirements apply to your build

Package reviewers can use `--active-deps` to see whether a change applies to
the Python environment running the command. Add `--extra` for every extra
you ship. For example, an upgrade from [urllib3 2.5.0](https://pypi.org/project/urllib3/2.5.0/)
to [2.6.0](https://pypi.org/project/urllib3/2.6.0/) changes the dependency for
Zstandard support but does not add a dependency to a base install:

```sh
wheel-audit tests/fixtures/urllib3-2.5.0-py3-none-any.whl \
  tests/fixtures/urllib3-2.6.0-py3-none-any.whl --active-deps --extra zstd
```

On CPython 3.13, the applicable change is from `zstandard` to
`backports-zstd`. On CPython 3.14, the newer wheel declares no extra package
for Zstandard. Omit `--extra zstd` and neither package appears in the
applicable list. These older versions illustrate the metadata change, not a
recommendation to install them.

Run the tool in the interpreter and platform you deploy. The report is
labeled with the running environment, and a requested extra a wheel does
not advertise is reported separately. This view is independent of
`--target-python`, which checks only the version declaration. It evaluates
direct metadata markers and neither resolves versions nor verifies installs.
The full metadata diff and `--fail-on-change` still cover all declarations.
The optional JSON field is `active_dependencies`.

## Review a wheel’s license declarations

A release can add an SPDX expression without changing the license files it
ships. For example, the original [packaging 25.0](https://pypi.org/project/packaging/25.0/#files)
and [26.0](https://pypi.org/project/packaging/26.0/#files) wheels both contain
three declared license files, but only 26.0 declares the SPDX expression.

```sh
wheel-audit tests/fixtures/packaging-25.0-py3-none-any.whl \
  tests/fixtures/packaging-26.0-py3-none-any.whl --license-metadata
```

This view shows the expression as written, whether the legacy License field
is present, legacy license classifiers, and each declared file. For metadata
2.4 and later, a declared file must be a regular archive entry at its exact
path under `.dist-info/licenses/`. Older placement is not checked. The
optional JSON key is `license_metadata`. This report does not affect
`--fail-on-change`, validate SPDX syntax, compare license file contents, or
determine the legal license. An added expression does not prove relicensing.

## Reproduce the checks

```sh
python tests/fetch_wheels.py
python tests/fetch_inventories.py
python -m unittest discover -s tests -v
```

The [fixture manifest](tests/fixtures/provenance.json) pins the SHA-256 hashes and PyPI file URLs of seventeen published wheels. No upstream binaries are bundled. The [inventory manifest](tests/fixtures/inventory-provenance.json) records seven frozen PyPI version inventories, their capture dates, original response hashes and projection hashes. Each projection preserves release identity and the filename and package type of every file, plus each wheel’s file-level Requires-Python and yank flag. Tests no longer depend on mutable live PyPI JSON. After downloading the hash-pinned wheels, the tests and CLI run offline. To check current PyPI metadata without overwriting fixtures, run `python tests/fetch_inventories.py --compare-live`. A raw-response change alone is reported separately from a changed projection; exit status 3 indicates changed projected metadata. See [the inventory QA notes](docs/frozen-inventories.md). The actual wheel formats are described in the [Python Packaging User Guide](https://packaging.python.org/en/latest/specifications/binary-distribution-format/).

### Check command changes before upgrading

If scripts, cron jobs or CI call a command installed by a Python package, compare
the wheel's command declarations before upgrading:

```sh
wheel-audit old.whl new.whl --console-scripts
wheel-audit old.whl new.whl --fail-on-console-change --format json
```

The optional comparison reports added, removed and retargeted commands in
`[console_scripts]`. For example, Hugging Face Hub 1.0.0 no longer declares
`huggingface-cli`; it still declares `hf` and `tiny-agents`. In pytest
6.0.0 both command names stayed the same while their targets changed from
`pytest:main` to `pytest:console_main`.

The console-specific gate implies the comparison and returns 3 when one of
those changes is found. The default report and `--fail-on-change` retain
their existing scope. These flags inspect the
[entry point declarations](https://packaging.python.org/en/latest/specifications/entry-points/)
only. They do not install either wheel, import target code, check whether a
target is callable, or cover GUI scripts, plugin groups, and scripts shipped
outside this metadata. A missing file is reported separately from a parsed
file; malformed input returns 2.

## Check whether a release dropped a deployment target

`wheel-coverage` compares two saved PyPI version JSON responses. It does not download or install wheels. For example, PyPI's PyTorch 2.2.2 release included a CPython 3.11 wheel for Intel Macs, but 2.3.0 did not:

```sh
curl -fsS https://pypi.org/pypi/torch/2.2.2/json -o torch-old.json
curl -fsS https://pypi.org/pypi/torch/2.3.0/json -o torch-new.json
wheel-coverage torch-old.json torch-new.json --python 3.11.9 \
  --tag cp311-none-macosx_10_9_x86_64 --fail-on-loss
```

Give one exact Python version and the accepted wheel tags for **one** target. Repeat `--tag` for alternatives accepted by that same machine (for example, an ABI-compatible or pure Python wheel). Run separately for other machines. On the actual target, `python -m pip debug --verbose` can help identify its accepted tags. An incomplete tag list can report a loss even though another compatible wheel exists.

The report shows eligible wheel filenames, matching files excluded because they were yanked or declared an incompatible Python version, and whether coverage was retained, lost, gained, or unavailable in both releases. A missing file-level Python restriction is treated as no declared restriction. Source archives, other indexes, dependencies, and whether code runs after installation are outside the check.

The command exits with status 3 only for a loss with `--fail-on-loss`. It exits with status 2 for invalid input. The existing `wheel-audit` command still compares the contents of two specific wheel archives.

For a release where a wheel arrived later, see the [verified lxml release-day coverage case study](docs/lxml-release-day-coverage.md). It reconstructs date-filtered inventories from current PyPI metadata and checks three deployment targets at two cutoffs.

For an unchanged wheel tag that became ineligible, see the [OpenSoundscape yank and Python patch-version case study](docs/opensoundscape-wheel-eligibility.md). It uses three frozen inventories and seven reproducible checks, including a target that remains unavailable even though the loss gate returns zero.
