"""Supplemental edge cases for archive entries, not integration fixtures."""
import unittest
from email.message import EmailMessage
from stat import S_IFLNK
from zipfile import ZipInfo

from wheel_audit import license_metadata


class LicenseEntryTests(unittest.TestCase):
    def test_only_exact_unique_regular_entries_count(self):
        msg = EmailMessage()
        for name in ("NOTICE", "legal/LICENSE", "COPYING", "LICENSE"):
            msg["License-File"] = name
        prefix = "example-1.dist-info/licenses/"
        entry = ZipInfo("example-1.dist-info/METADATA")
        link = ZipInfo(prefix + "COPYING")
        link.create_system = 3
        link.external_attr = (S_IFLNK | 0o777) << 16
        entries = [
            ZipInfo("other-1.dist-info/licenses/LICENSE"),
            ZipInfo(prefix + "legal/LICENSE"),
            ZipInfo(prefix + "NOTICE"),
            ZipInfo(prefix + "NOTICE"),
            link,
        ]
        actual = license_metadata(msg, entry, entries, "2.4")["declared_files"]
        self.assertEqual(actual, {"NOTICE": "duplicate", "legal/LICENSE": "present",
                                  "COPYING": "not-a-regular-file", "LICENSE": "missing"})

    def test_rejects_unsafe_modern_relative_paths(self):
        for name in ("../LICENSE", "/LICENSE", "C:LICENSE", "legal\\LICENSE"):
            with self.subTest(name=name):
                msg = EmailMessage()
                msg["License-File"] = name
                with self.assertRaisesRegex(ValueError, "relative License-File"):
                    license_metadata(msg, ZipInfo("example-1.dist-info/METADATA"), [], "2.4")
