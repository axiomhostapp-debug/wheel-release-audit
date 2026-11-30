"""Integration checks using byte-for-byte upstream wheels."""
import hashlib
import json
import subprocess
import sys
import unittest
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"
ROOT = FIXTURES.parent.parent


def audit(before, after, *args):
    return subprocess.run(
        [sys.executable, "-m", "wheel_audit", str(FIXTURES / before), str(FIXTURES / after), *args],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )


A, B = [f"click-{v}-py3-none-any.whl" for v in ("8.1.7", "8.2.1")]
C, D = [f"requests-{v}-py3-none-any.whl" for v in ("2.31.0", "2.32.4")]

BOTO_OLD, BOTO_NEW = [f"boto3-{v}-py3-none-any.whl" for v in ("1.42.97", "1.43.0")]

MS_CPYTHON, MS_FREE_THREADED = [
    f"MarkupSafe-3.0.2-cp313-{abi}-manylinux_2_17_x86_64.manylinux2014_x86_64.whl"
    for abi in ("cp313", "cp313t")
]


class RealReleaseTests(unittest.TestCase):
    def test_fixtures_match_index_hashes(self):
        for item in json.loads((FIXTURES / "provenance.json").read_text()):
            with self.subTest(file=item["file"]):
                self.assertEqual(hashlib.sha256((FIXTURES / item["file"]).read_bytes()).hexdigest(),
                                 item["sha256"])

    def test_click_dependency_and_python_changes(self):
        r = audit(A, B, "--format", "json", "--fail-on-change")
        self.assertEqual(r.returncode, 3, r.stderr)
        d = json.loads(r.stdout)
        self.assertTrue(d["requires_python_changed"])
        self.assertEqual((d["before"]["requires_python"], d["after"]["requires_python"]),
                         (">=3.7", ">=3.10"))
        self.assertEqual(d["dependency_changes"], {
            "importlib-metadata": {"removed": ['importlib-metadata ; python_version < "3.8"'], "added": []}
        })

    def test_requests_raises_python_without_dependency_drift(self):
        r = audit(C, D, "--format", "json")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual((d["before"]["requires_python"], d["after"]["requires_python"]),
                         (">=3.7", ">=3.8"))
        self.assertEqual(d["dependency_changes"], {})
        self.assertEqual(d["tag_changes"], {"added": [], "removed": []})

    def test_reverse_reports_added_not_removed(self):
        r = audit(B, A, "--format", "json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["dependency_changes"]["importlib-metadata"],
                         {"removed": [], "added": ['importlib-metadata ; python_version < "3.8"']})

    def test_same_version_detects_cpython_abi_change(self):
        r = audit(MS_CPYTHON, MS_FREE_THREADED, "--format", "json", "--fail-on-change")
        self.assertEqual(r.returncode, 3, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual((d["before"]["version"], d["after"]["version"]), ("3.0.2", "3.0.2"))
        self.assertEqual((d["before"]["requires_python"], d["after"]["requires_python"]),
                         (">=3.9", ">=3.9"))
        self.assertFalse(d["requires_python_changed"])
        self.assertEqual(d["dependency_changes"], {})
        self.assertEqual(d["extra_changes"], {"added": [], "removed": []})
        self.assertEqual(d["tag_changes"], {
            "removed": ["cp313-cp313-manylinux2014_x86_64", "cp313-cp313-manylinux_2_17_x86_64"],
            "added": ["cp313-cp313t-manylinux2014_x86_64", "cp313-cp313t-manylinux_2_17_x86_64"],
        })

    def test_same_artifact_reports_no_difference(self):
        r = audit(A, A, "--fail-on-change")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("No differences in the tracked metadata.", r.stdout)

    def test_mismatched_projects_are_rejected(self):
        r = audit(A, D)
        self.assertEqual(r.returncode, 2)
        self.assertIn("same project", r.stderr)
        self.assertEqual(r.stdout, "")

    def test_missing_input_is_rejected_without_traceback(self):
        r = audit("click-0.0.0-py3-none-any.whl", B)
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("Traceback", r.stderr)

    def test_target_gate_blocks_published_boto3_python_39_drop(self):
        r = audit(BOTO_OLD, BOTO_NEW, "--target-python", "3.9.21", "--require-target-python",
                  "--format", "json")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(json.loads(r.stdout)["python_target"],
                         {"version": "3.9.21", "before": "allowed", "after": "excluded"})

    def test_target_gate_allows_published_boto3_on_python_310_despite_other_changes(self):
        r = audit(BOTO_OLD, BOTO_NEW, "--target-python", "3.10.0", "--require-target-python")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Python 3.10.0 (Requires-Python only): allowed -> allowed", r.stdout)
        self.assertEqual(audit(BOTO_OLD, BOTO_NEW, "--target-python", "3.10.0",
                               "--require-target-python", "--fail-on-change").returncode, 3)

    def test_target_is_report_only_without_gate(self):
        r = audit(A, B, "--target-python", "3.9.21")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("allowed -> excluded", r.stdout)
        self.assertNotIn("python_target", json.loads(audit(A, B, "--format", "json").stdout))

    def test_target_gate_checks_candidate_even_if_metadata_unchanged(self):
        r = audit(B, B, "--target-python", "3.9.21", "--require-target-python")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("excluded -> excluded", r.stdout)

    def test_target_argument_validation(self):
        for args in (("--require-target-python",), ("--target-python", "3.9"),
                     ("--target-python", "3.9.21rc1")):
            with self.subTest(args=args):
                r = audit(A, B, *args)
                self.assertEqual(r.returncode, 2)
                self.assertEqual(r.stdout, "")

    def test_strict_gate_does_not_treat_missing_metadata_as_an_allowance(self):
        old = "requests-2.18.4-py2.py3-none-any.whl"
        r = audit(C, old, "--target-python", "3.9.21", "--require-target-python", "--format", "json")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(json.loads(r.stdout)["python_target"],
                         {"version": "3.9.21", "before": "allowed", "after": "not-declared"})
