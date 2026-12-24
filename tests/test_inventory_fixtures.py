"""Regression checks for frozen inventory provenance."""
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from fetch_inventories import ROOT, compare_live, project, verify


class FrozenInventories(unittest.TestCase):
    def test_all_fixture_hashes_verify_without_network(self):
        with patch("fetch_inventories.urlopen", side_effect=AssertionError("network used")):
            self.assertEqual(len(verify()), 7)

    def test_changed_bytes_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in verify():
                shutil.copy(ROOT / name, root / name)
            shutil.copy(ROOT / "inventory-provenance.json", root)
            target = root / "torch-2.2.2.json"
            target.write_bytes(target.read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                verify(root)

    def test_projection_preserves_duplicates_and_coverage_metadata(self):
        data = json.loads((ROOT / "requests-2.32.0.json").read_text())
        file_entry = dict(data["urls"][0])
        file_entry["yanked"] = not file_entry["yanked"]
        data["urls"].append(file_entry)
        data["info"]["description"] = "irrelevant"
        projected = project(data)
        self.assertNotIn("description", projected["info"])
        self.assertEqual(len(projected["urls"]), len(data["urls"]))
        self.assertIn(file_entry, projected["urls"])


    def test_live_comparison_distinguishes_irrelevant_and_relevant_changes(self):
        name = "requests-2.32.2.json"
        manifest = {name: verify()[name]}
        original = (ROOT / name).read_bytes()
        changed = json.loads(original)
        changed["info"]["summary"] = "changed irrelevant metadata"
        with patch("fetch_inventories.urlopen", return_value=io.BytesIO(json.dumps(changed).encode())):
            self.assertEqual(compare_live(ROOT, manifest), [])
        for entry in changed["urls"]:
            if entry["packagetype"] == "bdist_wheel":
                entry["yanked"] = not entry["yanked"]
        with patch("fetch_inventories.urlopen", return_value=io.BytesIO(json.dumps(changed).encode())):
            self.assertEqual(compare_live(ROOT, manifest), [name])
        self.assertEqual((ROOT / name).read_bytes(), original)
