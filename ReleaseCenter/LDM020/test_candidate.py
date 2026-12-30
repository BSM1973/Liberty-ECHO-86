"""Checks on the input policy, independent of production signing credentials."""
from pathlib import Path
import re
import tempfile
import unittest
from candidate import SHA, SIZE, PKG, EXPECTED, verify_pkg


class FrozenPackage(unittest.TestCase):
    def test_signing_script(self):
        script=Path(__file__).with_name('sign.sh').read_text()
        self.assertEqual(script.count('notarytool submit '),1)
        self.assertNotIn('go build',script)
        steps=['app=expand(', 'security import ', 'codesign --force', 'productbuild --component',
               'notarytool submit ', 'notarytool wait ', "!='Accepted'", 'stapler staple ',
               'stapler validate ', 'spctl --assess ', 'Package permission check failed', 'mkdir "$dest"']
        positions=[script.index(step) for step in steps]
        self.assertEqual(positions,sorted(positions))
        snippets=re.findall(r"<<'PY'\n(.*?)\nPY\n",script,re.DOTALL)
        self.assertEqual(len(snippets),3)
        self.assertIn('Package permission check failed',snippets[2])
        for snippet in snippets:
            compile(snippet,'sign.sh','exec')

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
