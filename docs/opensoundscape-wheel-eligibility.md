# Same wheel tag, different eligibility: OpenSoundscape 0.13.2–0.13.4

A pure-Python wheel can retain its filename tag across releases and still become ineligible for a target. The OpenSoundscape release inventories show two independent reasons: a yanked file and a Python patch-version exclusion.

## Observed evidence

The PyPI version JSON was captured December 29, 2026 at 00:07 UTC. Each inventory contains one `py3-none-any` wheel and one source archive. The 0.13.3 wheel was uploaded December 9 at 17:07 UTC and is now yanked; PyPI records the reason as "broken wheel/build." The next wheel was uploaded December 10 at 00:29 UTC and is not yanked in this snapshot. These timestamps are upload times, not the time of the yank.

| Release | Python 3.11.0 permitted by file metadata | Python 3.11.1 permitted by file metadata | Wheel currently yanked |
| --- | --- | --- | --- |
| [0.13.2](https://pypi.org/pypi/opensoundscape/0.13.2/json) | Yes | Yes | No |
| [0.13.3](https://pypi.org/pypi/opensoundscape/0.13.3/json) | No | Yes | Yes |
| [0.13.4](https://pypi.org/pypi/opensoundscape/0.13.4/json) | No | Yes | No |

Both 0.13.3 and 0.13.4 specify `!=3.11.0,<3.14,>=3.10` on the wheel. The earlier release permits both 3.11 patch targets but also excludes 3.14.x.

## Reproduce and interpret

The [frozen projections](examples/opensoundscape/) preserve release identity, filenames, package types, wheel-level Python requirements, and yank flags. The [provenance manifest](examples/opensoundscape/provenance.json) records source URLs, UTC capture time, and SHA-256 hashes of original responses and projections. No wheel binaries are included. From the repository root with the CLI installed, compare 0.13.3 and 0.13.4:

```sh
wheel-coverage docs/examples/opensoundscape/opensoundscape-0.13.3.json \
  docs/examples/opensoundscape/opensoundscape-0.13.4.json \
  --python 3.11.0 --tag py3-none-any --fail-on-loss
```

The report returns `unavailable` and exit 0. On both releases, no eligible wheel exists for 3.11.0 under this audit policy. Change the target to 3.11.1 and the report returns `gained`, also exit 0. A successful loss gate does not by itself guarantee coverage: it detects regressions, not targets that were already unavailable. A deployment check should also verify that the newer eligible list is nonempty.

Verified at commit `d8d8cd3e08e876d1f79e45f34d2c6d1c286b88ff` against the frozen per-file projections:

| Before → After | Python target | Status | Exit | Newer matching wheel exclusions |
| --- | --- | --- | ---: | --- |
| 0.13.2 → 0.13.3 | 3.11.1 | lost | 3 | yanked |
| 0.13.2 → 0.13.3 | 3.11.0 | lost | 3 | yanked, requires-python |
| 0.13.3 → 0.13.4 | 3.11.1 | gained | 0 | None |
| 0.13.3 → 0.13.4 | 3.11.0 | unavailable | 0 | requires-python |
| 0.13.2 → 0.13.4 | 3.11.0 | lost | 3 | requires-python |
| 0.13.2 → 0.13.4 | 3.11.1 | retained | 0 | None |
| 0.13.2 → 0.13.4 | 3.14.0 | unavailable | 0 | requires-python |

To verify the preserved projection hashes, run from the repository root:

```sh
python - <<'PYCODE'
import hashlib
import json
from pathlib import Path

root = Path("docs/examples/opensoundscape")
for name, record in json.loads((root / "provenance.json").read_text()).items():
    actual = hashlib.sha256((root / name).read_bytes()).hexdigest()
    assert actual == record["projection_sha256"], name
    print(name, "OK")
PYCODE
```

The original responses contained two entries per release. The projection omits other metadata, so the original response hashes are provenance, not hashes of the committed files. The current PyPI JSON may differ from the captured snapshot.

## Limits

The [PyPA file-yanking specification](https://packaging.python.org/en/latest/specifications/file-yanking/) permits a yank to be changed and some installers can use an exact pin or lock to accept yanked files. This tool deliberately excludes them. The snapshot does not prove when the yank took effect, diagnose the underlying build problem, resolve dependencies, test source-distribution builds, or establish runtime compatibility. The versions are evidence for the audit, not package-install recommendations.
