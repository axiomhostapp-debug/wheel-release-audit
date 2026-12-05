# Verify a wheel's PyPI publisher before approving an upgrade

Wheel Release Audit shows what changed in a wheel. It does not verify who published it. If your release policy requires a particular upstream repository, use PyPI's verifier on the exact candidate file before letting a build install it. Keep the expected repository in your own policy, not in data supplied by the candidate wheel or its provenance file.

## Reproduce with two real Requests releases

These older versions illustrate different provenance states. Neither wheel is installed or imported in this check.

1. Download the universal wheel for [Requests 2.33.1](https://pypi.org/project/requests/2.33.1/#files) and the corresponding [provenance JSON](https://pypi.org/integrity/requests/2.33.1/requests-2.33.1-py3-none-any.whl/provenance). Save the JSON as `provenance-2.33.1.json`.
2. Download the universal wheel for [Requests 2.32.5](https://pypi.org/project/requests/2.32.5/#files). PyPI's [provenance endpoint for that wheel](https://pypi.org/integrity/requests/2.32.5/requests-2.32.5-py3-none-any.whl/provenance) returns 404 with a message that no provenance is available.
3. Use a separate Python environment for the verifier. The examples below were checked on Python 3.12 with `pypi-attestations==0.0.32`.

| Wheel | SHA-256 returned by the local file check |
| --- | --- |
| `requests-2.33.1-py3-none-any.whl` | `4e6d1ef462f3626a1f0a0a9c42dd93c63bad33f9f1c1937509b8c5c8718ab56a` |
| `requests-2.32.5-py3-none-any.whl` | `2462f94637a34fd532264295e186976db0f5d453d1cdd31473c85a6a161affb6` |

From the directory containing the newer wheel and its JSON:

```sh
pypi-attestations verify pypi --offline \
  --provenance-file provenance-2.33.1.json \
  --repository https://github.com/psf/requests \
  requests-2.33.1-py3-none-any.whl
```

The verifier returned `OK` and exit code 0. The [PyPI Publish record](https://pypi.org/project/requests/2.33.1/#provenance) identifies `psf/requests` and its [publishing workflow at the recorded commit](https://github.com/psf/requests/blob/111d2b77790bf49943c0dfa09b365371c24aec7e/.github/workflows/publish.yml). With the same files and `--repository https://github.com/pypa/sampleproject`, the verifier returned exit code 1 and reported the publisher mismatch. A separate local copy with only its ZIP comment changed also returned exit code 1, this time because the distribution digest no longer matched.

## Decide what to do with each result

| Result | Action |
| --- | --- |
| Verified against the expected repository | Record the wheel digest and repository in the review. Run dependency, compatibility and runtime checks separately. |
| Published file has no provenance | Hold it if attestations are required. Treat an exception as a policy decision, not as successful verification. |
| Wrong publisher or wrong digest | Do not approve the file under the current policy. Check the expected repository and artifact against an independent upstream source. |
| Download, trust refresh or service failure | Mark verification incomplete and retry. A network error does not show that provenance is absent. |

The offline example verifies previously fetched files without refreshing Sigstore trust metadata. For a live check use the [documented online verifier](https://docs.pypi.org/attestations/consuming-attestations/). A PyPI Publish attestation binds an artifact to its publishing identity; it does not prove how the code was built or that the code is safe.
