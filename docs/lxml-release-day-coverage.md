# Reconstructing a release-day wheel gap: lxml 5.4.0

A dependency upgrade can pass a coverage check today even if the same target had no matching wheel on release day. This example is useful when reviewing a CI failure on an older Alpine Linux ARM64 image. Both lxml releases declare Python >=3.6; checking that declaration alone does not reveal the timing difference.

## Evidence

The [lxml 5.3.2](https://pypi.org/project/lxml/5.3.2/#files) ARM64 and x86-64 CPython 3.7 musllinux 1.2 wheels were uploaded April 5, 2025. For [lxml 5.4.0](https://pypi.org/project/lxml/5.4.0/#files), the x86-64 wheel arrived April 23 and the corresponding ARM64 wheel arrived May 7. The CPython 3.8 ARM64 wheel arrived April 23.

Captured from PyPI version JSON on December 25, 2026:

| Version | Current file count | SHA-256 of original JSON |
| --- | ---: | --- |
| 5.3.2 | 138 | `a737ce5bc3d6e46ea62bf28fbabc5129b90b28b3f86b1fa36d15ffc9317ae793` |
| 5.4.0 | 132 | `cfde42f2276b61e0c92253f48263dcb2ee2df4b8c1e2fcddba7803ef10a55032` |

## Reproduce

Run in a clean working directory with this project's CLI installed. Save the original responses before filtering. The cutoffs are exclusive UTC midnights. This procedure reconstructs inventories based on today's observed upload timestamps; it is not a historical archive.

```sh
curl -fsS https://pypi.org/pypi/lxml/5.3.2/json -o lxml-5.3.2.json
curl -fsS https://pypi.org/pypi/lxml/5.4.0/json -o lxml-5.4.0.json
sha256sum lxml-5.3.2.json lxml-5.4.0.json
python - <<'PY'
import datetime
import json
from pathlib import Path

for date in ("2025-04-24", "2025-05-08"):
    cutoff = datetime.datetime.fromisoformat(date + "T00:00:00+00:00")
    for version in ("5.3.2", "5.4.0"):
        data = json.loads(Path(f"lxml-{version}.json").read_text())
        data["urls"] = [
            entry for entry in data["urls"]
            if datetime.datetime.fromisoformat(
                entry["upload_time_iso_8601"].replace("Z", "+00:00")
            ) < cutoff
        ]
        Path(f"lxml-{version}-before-{date}.json").write_text(
            json.dumps(data, sort_keys=True)
        )
PY
```

Example of the release-day ARM64 check:

```sh
wheel-coverage lxml-5.3.2-before-2025-04-24.json \
  lxml-5.4.0-before-2025-04-24.json --python 3.7.17 \
  --tag cp37-cp37m-musllinux_1_2_aarch64 --fail-on-loss
```

The eligible older file was `lxml-5.3.2-cp37-cp37m-musllinux_1_2_aarch64.whl`. The newer eligible list was empty; exit status was 3. The equivalent May cutoff retained the target, with `lxml-5.4.0-cp37-cp37m-musllinux_1_2_aarch64.whl` eligible and exit status 0.

## Verified results

Repeat the command for each cutoff using the Python version and exact tag below. Tested against the repository's December 24 merged commit `d0a20e0002fbe3c2ffb17ae1e6929de33541b22c`.

| Python | Exact tag | Before Apr 24 UTC | Before May 8 UTC |
| --- | --- | --- | --- |
| 3.7.17 | cp37-cp37m-musllinux_1_2_aarch64 | lost / 3 | retained / 0 |
| 3.7.17 | cp37-cp37m-musllinux_1_2_x86_64 | retained / 0 | retained / 0 |
| 3.8.20 | cp38-cp38-musllinux_1_2_aarch64 | retained / 0 | retained / 0 |

All six reports matched the independently checked filenames, statuses and exit codes. The existing 39-test suite also passed. The date-filtered 5.4.0 inventory contains 129 files before April 24 and 132 before May 8; the older inventory contains 138 at both cutoffs.

## Limits

PyPI metadata can change. Fresh hashes may differ, deleted artifacts cannot be recovered by filtering, and current yank flags do not establish historical yank status. Keep actual contemporaneous inventory snapshots for future incident investigations. The CLI checks supplied tags only. It does not resolve dependencies, build a source distribution, install wheels, or prove that an application runs. These historical versions illustrate the coverage gap and are not installation recommendations.
