"""Portable regressions for installer placement and frozen payload checks.

These do not replace the real pkgbuild/productbuild/installer job on macOS.
Run: python3 -m unittest discover -s ReleaseCenter/arrangia/macos -p 'test_*.py'
"""
import importlib.util
import json
from pathlib import Path
import plistlib
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("package_support", HERE / "package_support.py")
support = importlib.util.module_from_spec(spec)
spec.loader.exec_module(support)


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.expanded = self.root / "expanded"
        self.expanded.mkdir()
        self.roots = self.root / "roots"
        self.distribution = (HERE / "Distribution.xml.in").read_text().replace("@VERSION@", support.VERSION)
        (self.expanded / "Distribution").write_text(self.distribution)
        for kind in (*support.FORMATS, "documentation"):
            component = self.expanded / f"arrangia-{kind}.pkg"
            component.mkdir()
            (component / "PackageInfo").write_text(
                f'<pkg-info identifier="com.libertymusicsoftware.arrangia.{kind}" '
                'version="0.3.1" install-location="/"><relocate/></pkg-info>')
            location = (support.FORMATS[kind] / "Contents/Info.plist" if kind in support.FORMATS
                        else support.DOC_DIR / "INSTALLATION.md")
            for base in (self.roots / kind, component / "Payload"):
                target = base / location
                target.parent.mkdir(parents=True, mode=0o755)
                target.write_bytes(b"Exact approved bytes\n")

    def test_empty_relocation_container_is_harmless(self):
        result = support.inspect(self.expanded, self.roots)
        self.assertEqual(len(result["components"]), 4)

    def test_active_bundle_relocation_is_rejected(self):
        package = self.expanded / "arrangia-standalone.pkg/PackageInfo"
        package.write_text(package.read_text().replace("<relocate/>", '<relocate><bundle id="com.libertymusicsoftware.arrangia"/></relocate>'))
        with self.assertRaisesRegex(ValueError, "Relocatable"):
            support.inspect(self.expanded, self.roots)

    def test_active_product_locator_is_rejected(self):
        (self.expanded / "Distribution").write_text(self.distribution.replace(
            "</installer-gui-script>", '<locator><search type="component"/></locator></installer-gui-script>'))
        with self.assertRaisesRegex(ValueError, "must not relocate"):
            support.inspect(self.expanded, self.roots)

    def test_payload_byte_change_is_rejected(self):
        path = self.expanded / "arrangia-vst3.pkg/Payload" / support.FORMATS["vst3"] / "Contents/Info.plist"
        path.write_bytes(b"Replaced binary payload")
        with self.assertRaisesRegex(ValueError, "Payload changed"):
            support.inspect(self.expanded, self.roots)

    def test_sibling_format_receipt_collision_is_rejected(self):
        path = self.expanded / "arrangia-standalone.pkg/PackageInfo"
        path.write_text(path.read_text().replace("arrangia.standalone", "arrangia.au"))
        with self.assertRaisesRegex(ValueError, "receipt ID"):
            support.inspect(self.expanded, self.roots)

    def test_component_configuration_disables_relocation(self):
        path = self.root / "components.plist"
        bundle = str(support.FORMATS["au"])
        path.write_bytes(plistlib.dumps([{"RootRelativeBundlePath": bundle, "BundleIsRelocatable": True}]))
        support.set_relocation(path, bundle)
        self.assertIs(plistlib.loads(path.read_bytes())[0]["BundleIsRelocatable"], False)
        with self.assertRaisesRegex(ValueError, "different bundle location"):
            support.set_relocation(path, str(support.FORMATS["standalone"]))


class NotaryHistoryTests(unittest.TestCase):
    candidate = "LIBERTY-arrangia-macOS-Universal-v0.3.1-CANDIDATE-NOT-FOR-DISTRIBUTION.pkg"
    submission_id = "cb23186c-f3a1-4f71-bc04-8795f39fca45"

    def test_team_id_trims_only_outer_whitespace_and_requires_exact_format(self):
        self.assertEqual(support.normalize_apple_team_id(" \t\r\nAB12CD34EF\r\n "), "AB12CD34EF")
        self.assertEqual(support.normalize_apple_team_id("AB12CD34EF"), "AB12CD34EF")
        for invalid in ("AB12 CD34EF", "AB12\nCD34EF", "ab12cd34ef", "AB12CD34E", "AB12CD34EFG", "AB12CD34E!"):
            with self.subTest(value=invalid), self.assertRaises(ValueError) as error:
                support.normalize_apple_team_id(invalid)
            self.assertNotIn(invalid, str(error.exception))

    def history(self, status):
        return {"history": [{"id": self.submission_id, "name": self.candidate, "status": status}]}

    def test_accepted_blocks_a_fresh_runner(self):
        with self.assertRaisesRegex(ValueError, self.submission_id + ", status Accepted"):
            support.check_notary_history(self.history("Accepted"), self.candidate)

    def test_in_progress_blocks_a_fresh_runner(self):
        with self.assertRaisesRegex(ValueError, self.submission_id + ", status In Progress"):
            support.check_notary_history(self.history("In Progress"), self.candidate)

    def test_invalid_is_the_only_existing_status_allowing_a_new_candidate(self):
        result = support.check_notary_history(self.history("Invalid"), self.candidate)
        self.assertEqual(result["previous_invalid_ids"], [self.submission_id])
        for status in ("Rejected", "Unknown", "Pending"):
            with self.subTest(status=status), self.assertRaisesRegex(ValueError, "already exists"):
                support.check_notary_history(self.history(status), self.candidate)

    def test_malformed_history_blocks_submission(self):
        for history in ({}, [], {"history": None}, {"history": [None]},
                        {"history": [{"name": self.candidate}]},
                        {"history": [{"id": "bad-id", "name": self.candidate, "status": "Invalid"}]}):
            with self.subTest(history=history), self.assertRaisesRegex(ValueError, "submission is blocked"):
                support.check_notary_history(history, self.candidate)

    def test_empty_or_other_product_history_allows_first_submission(self):
        self.assertEqual(support.check_notary_history({"history": []}, self.candidate)["status"], "passed")
        history = self.history("Accepted")
        history["history"][0]["name"] = "another-product.pkg"
        self.assertEqual(support.check_notary_history(history, self.candidate)["status"], "passed")

    def test_redaction_preserves_json_and_cleans_usage_errors(self):
        secrets = ('example@example.invalid', 'test-application-password', 'test-"p12"-password')
        message = " / ".join(secrets)
        redacted = support.redact_notary_text(json.dumps({"id": self.submission_id, "message": message}), secrets)
        self.assertEqual(json.loads(redacted)["id"], self.submission_id)
        self.assertEqual(json.loads(redacted)["message"], "[REDACTED] / [REDACTED] / [REDACTED]")
        malformed = "Usage error: " + message + " escaped: " + json.dumps(secrets[2])[1:-1]
        cleaned = support.redact_notary_text(malformed, secrets)
        self.assertNotIn("test-", cleaned)
        self.assertNotIn("example@example.invalid", cleaned)


if __name__ == "__main__":
    unittest.main()
