import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"


class Coverage(unittest.TestCase):
    def run_cli(self, before, after, *tags, python="3.11.9", gate=True):
        cmd = [sys.executable, "-m", "wheel_coverage", str(FIXTURES / before),
               str(FIXTURES / after), "--python", python]
        for tag in tags:
            cmd += ["--tag", tag]
        if gate:
            cmd += ["--fail-on-loss"]
        return subprocess.run(cmd, text=True, capture_output=True, check=False)

    def torch(self, *tags, **kwargs):
        return self.run_cli("torch-2.2.2.json", "torch-2.3.0.json", *tags, **kwargs)

    def requests(self, **kwargs):
        return self.run_cli("requests-2.32.0.json", "requests-2.32.2.json", "py3-none-any", **kwargs)

    def test_intel_macos_loss(self):
        tag = "cp311-none-macosx_10_9_x86_64"
        result = self.torch(tag)
        self.assertEqual(result.returncode, 3, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "lost")
        self.assertEqual(report["before"]["eligible"], [f"torch-2.2.2-{tag}.whl"])
        self.assertEqual(report["after"]["eligible"], [])
        self.assertEqual(self.torch(tag, gate=False).returncode, 0)

    def test_control_targets_retain_wheels(self):
        for tag in ("cp311-none-macosx_11_0_arm64", "cp311-cp311-manylinux1_x86_64"):
            with self.subTest(tag=tag):
                result = self.torch("py3-none-any", tag)
                self.assertEqual(result.returncode, 0, result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(report["status"], "retained")
                self.assertEqual(report["after"]["eligible"], [f"torch-2.3.0-{tag}.whl"])

    def test_yanked_wheel_does_not_count(self):
        result = self.requests()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "gained")
        self.assertEqual(report["before"]["excluded"], {"requests-2.32.0-py3-none-any.whl": ["yanked"]})

    def test_python_requirement(self):
        result = self.requests(python="3.7.17")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "unavailable")
        self.assertEqual(report["after"]["excluded"],
                         {"requests-2.32.2-py3-none-any.whl": ["requires-python"]})
        self.assertEqual(report["before"]["excluded"],
                         {"requests-2.32.0-py3-none-any.whl": ["yanked", "requires-python"]})

    def test_bad_input_is_not_a_coverage_loss(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "broken.json"
            path.write_text('{"info":{"name":[],"version":"2.3.0"},"urls":[]}')
            result = self.run_cli("torch-2.2.2.json", path, "py3-none-any")
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")
            self.assertIn("invalid release name", result.stderr)
        for before, after in (("torch-2.3.0.json", "torch-2.2.2.json"),
                              ("torch-2.2.2.json", "requests-2.32.2.json")):
            result = self.run_cli(before, after, "py3-none-any")
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")

    def test_compressed_target_not_silently_accepted(self):
        result = self.torch("py2.py3-none-any")
        self.assertEqual(result.returncode, 2)
        self.assertIn("uncompressed wheel tag", result.stderr)

    def test_pyarrow_older_python_loss_and_free_threaded_gain(self):
        targets = (
            ("3.10.19", "cp310-cp310-manylinux_2_28_x86_64", "lost", "unavailable", 3),
            ("3.15.0", "cp315-cp315t-manylinux_2_28_x86_64", "gained", "retained", 0),
            ("3.13.12", "cp313-cp313-manylinux_2_28_x86_64", "retained", "retained", 0),
        )
        for python, tag, first, second, first_code in targets:
            for old, new, status, code in (
                ("25.0.1", "26.0.1", first, first_code),
                ("26.0.1", "27.0.0", second, 0),
            ):
                with self.subTest(python=python, old=old, new=new):
                    result = self.run_cli(f"pyarrow-{old}.json", f"pyarrow-{new}.json", tag, python=python)
                    self.assertEqual(result.returncode, code, result.stderr)
                    report = json.loads(result.stdout)
                    self.assertEqual(report["status"], status)
                    for side, version in (("before", old), ("after", new)):
                        expected = (python == "3.13.12"
                                    or (python == "3.10.19" and version == "25.0.1")
                                    or (python == "3.15.0" and version != "25.0.1"))
                        self.assertEqual(report[side]["eligible"],
                                         [f"pyarrow-{version}-{tag}.whl"] if expected else [])
