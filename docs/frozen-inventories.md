# Reproducible release inventory checks

PyPI version JSON is mutable: metadata can be updated after a release. Full-response hashes for the two Torch inventories previously used by the tests no longer matched the live endpoint on December 23, 2026. Requests' two full-response hashes still matched. The cause of the Torch response differences was not established, and the original Torch response bytes were not recovered.

The committed fixtures are projections of version JSON downloaded from PyPI on that date. They retain every file entry, including source distributions, and the fields used by the coverage command. They are not claimed to be full original API responses. The [manifest](../tests/fixtures/inventory-provenance.json) records the source URL, capture date, number of entries, SHA-256 of the captured response and SHA-256 of the committed projection.

The default verifier checks local fixture integrity and never accesses the network. Use `python tests/fetch_inventories.py --compare-live` for an optional read-only comparison with the live API. It does not update the committed snapshots or silently accept coverage-relevant changes. The wheel artifact downloader independently enforces the existing SHA-256 pins.

## PyArrow example

Three consecutive public [PyArrow releases](https://pypi.org/project/pyarrow/#history) illustrate how wheel targets can change. The December 23, 2026 capture contains 42 wheels in 25.0.1, then 49 in each of 26.0.1 and 27.0.0. Independently comparing wheel filenames and file-level metadata found seven CPython 3.10 tags removed and fourteen CPython 3.15 tags added at 26.0.1; 35 tags remained common across all three.

| Explicit target | 25.0.1 → 26.0.1 | 26.0.1 → 27.0.0 |
| --- | --- | --- |
| CPython 3.10, Linux x86-64 manylinux 2.28 | Lost | Unavailable both |
| Free-threaded CPython 3.15, same platform | Gained | Retained |
| Regular CPython 3.13, same platform | Retained | Retained |

Run the loss case with the installed CLI:

```sh
wheel-coverage tests/fixtures/pyarrow-25.0.1.json tests/fixtures/pyarrow-26.0.1.json \
  --python 3.10.19 --tag cp310-cp310-manylinux_2_28_x86_64 --fail-on-loss
```

It exits 3. A target's other acceptable tags may change the answer; this is an exact-tag inventory comparison, not a complete resolver or runtime compatibility test. No PyArrow or Torch wheels are installed by these checks.
