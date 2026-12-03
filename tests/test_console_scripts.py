"""Command comparisons through the CLI using unmodified PyPI wheel files."""
import json
import unittest
from test_real_wheels import C, audit

HF_OLD = "huggingface_hub-0.36.0-py3-none-any.whl"
HF_NEW = "huggingface_hub-1.0.0-py3-none-any.whl"
PYTEST_OLD = "pytest-5.4.3-py3-none-any.whl"
PYTEST_NEW = "pytest-6.0.0-py3-none-any.whl"
OLD_CLI = {"huggingface-cli": "huggingface_hub.commands.huggingface_cli:main"}


class ConsoleScriptTests(unittest.TestCase):
    def test_hugging_face_removal_and_unchanged_targets(self):
        run = audit(HF_OLD, HF_NEW, "--console-scripts", "--format", "json")
        self.assertEqual(run.returncode, 0, run.stderr)
        scope = json.loads(run.stdout)["console_scripts"]
        self.assertEqual(scope["removed"], OLD_CLI)
        self.assertEqual(scope["added"], {})
        self.assertEqual(scope["retargeted"], {})
        self.assertEqual(scope["after"], {"status": "parsed", "scripts": {
            "hf": "huggingface_hub.cli.hf:main",
            "tiny-agents": "huggingface_hub.inference._mcp.cli:app",
        }})

    def test_reverse_removal_is_addition(self):
        run = audit(HF_NEW, HF_OLD, "--console-scripts", "--format", "json")
        self.assertEqual(run.returncode, 0, run.stderr)
        scope = json.loads(run.stdout)["console_scripts"]
        self.assertEqual(scope["added"], OLD_CLI)
        self.assertEqual(scope["removed"], {})

    def test_pytest_retargeting_is_detected_by_gate(self):
        run = audit(PYTEST_OLD, PYTEST_NEW, "--fail-on-console-change", "--format", "json")
        self.assertEqual(run.returncode, 3, run.stderr)
        scope = json.loads(run.stdout)["console_scripts"]
        self.assertEqual(scope["removed"], {})
        self.assertEqual(scope["added"], {})
        self.assertEqual(scope["retargeted"], dict.fromkeys(
            ("py.test", "pytest"), {"before": "pytest:main", "after": "pytest:console_main"}))

    def test_absent_is_not_an_error(self):
        run = audit(C, C, "--fail-on-console-change", "--format", "json")
        self.assertEqual(run.returncode, 0, run.stderr)
        scope = json.loads(run.stdout)["console_scripts"]
        self.assertEqual(scope["before"], {"status": "no-entry-points-file", "scripts": {}})

    def test_same_declared_scripts_pass_gate(self):
        run = audit(HF_NEW, HF_NEW, "--fail-on-console-change")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("No declared command changes.", run.stdout)

    def test_default_json_does_not_include_scripts(self):
        run = audit(HF_OLD, HF_NEW, "--format", "json")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn("console_scripts", json.loads(run.stdout))
        self.assertNotIn("console_scripts", json.loads(run.stdout)["before"])
