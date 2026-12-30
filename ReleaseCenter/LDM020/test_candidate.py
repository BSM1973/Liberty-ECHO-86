"""Checks on the input policy, independent of production signing credentials."""
from pathlib import Path
import tempfile
import unittest
from candidate import SHA, SIZE, PKG, EXPECTED, verify_pkg


class FrozenPackage(unittest.TestCase):
    def test_hashes(self):
        for value in (SHA, *EXPECTED.values()):
            self.assertRegex(value, r"^[a-f0-9]{64}$")
        self.assertEqual(len(set(EXPECTED.values())), 2)

    def test_reject_other_builds(self):
        with tempfile.TemporaryDirectory() as d:
            pkg = Path(d)/PKG
            for content in [b"", b"xar!", bytes(SIZE)]:
                pkg.write_bytes(content)
                with self.assertRaises(ValueError):
                    verify_pkg(pkg)
            alias = Path(d)/"other.pkg"
            alias.symlink_to(pkg)
            with self.assertRaises(ValueError):
                verify_pkg(alias)


if __name__ == "__main__":
    unittest.main()
