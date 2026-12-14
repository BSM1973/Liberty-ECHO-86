"""Portable regressions for installer placement and frozen payload checks.

These do not replace the real pkgbuild/productbuild/installer job on macOS.
Run: python3 -m unittest discover -s ReleaseCenter/arrangia/macos -p 'test_*.py'
"""
import importlib.util
import json
from pathlib import Path
import plistlib
import subprocess
import tempfile
import unittest
from unittest import mock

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
                'version="0.4.0" install-location="/"><relocate/></pkg-info>')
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


class RuntimeEntitlementTests(unittest.TestCase):
    def setUp(self):
        # Model codesign's inspection output, without claiming native signing on
        # the portable policy runner. The Mac job inspects the actual PKG.
        self.entitlements = {
            (kind, arch): ({support.HOSTING_ENTITLEMENT: True} if kind == "standalone" else {})
            for kind in support.FORMATS for arch in ("x86_64", "arm64")
        }
        self.runtime_missing = set()
        patcher = mock.patch.object(support.subprocess, "check_output", return_value="x86_64 arm64\n")
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(support.subprocess, "run", side_effect=self.codesign)
        patcher.start()
        self.addCleanup(patcher.stop)

    def codesign(self, command, **options):
        if "--verify" in command:
            return subprocess.CompletedProcess(command, 0, stdout=b"", stderr=b"")
        architecture = command[command.index("--architecture") + 1]
        kind = next(kind for kind, location in support.FORMATS.items() if location.name == Path(command[-1]).name)
        if "--entitlements" in command:
            value = self.entitlements[(kind, architecture)]
            data = plistlib.dumps(value) if value else b""
            return subprocess.CompletedProcess(command, 0, stdout=data, stderr=b"Executable=ARRANGIA\n")
        flags = "0x0(none)" if (kind, architecture) in self.runtime_missing else "0x10000(runtime)"
        description = (f"CodeDirectory v=20500 size=123 flags={flags}\n"
                       "Authority=Developer ID Application: Example\nTimestamp=Dec 14, 2026\n")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr=description)

    def test_expanded_pkg_proves_both_slices_and_app_only_exception(self):
        result = support.verify_package_entitlements(Path("expanded"))
        self.assertEqual(len(result["bundles"]), 3)
        for bundle in result["bundles"]:
            self.assertEqual({item["architecture"] for item in bundle["slices"]}, {"arm64", "x86_64"})
            for item in bundle["slices"]:
                expected = {support.HOSTING_ENTITLEMENT: True} if bundle["format"] == "standalone" else {}
                self.assertEqual(item["entitlements"], expected)
                self.assertIs(item["hardened_runtime"], True)
        entitlements_file = plistlib.loads((HERE / "Standalone.entitlements.plist").read_bytes())
        self.assertEqual(set(entitlements_file), {support.HOSTING_ENTITLEMENT})
        self.assertIs(entitlements_file[support.HOSTING_ENTITLEMENT], True)

    def test_missing_false_or_additional_app_entitlements_are_rejected(self):
        for changed in ({}, {support.HOSTING_ENTITLEMENT: False}, {support.HOSTING_ENTITLEMENT: 1},
                        {support.HOSTING_ENTITLEMENT: True, "com.apple.security.cs.allow-jit": True}):
            with self.subTest(entitlements=changed):
                self.entitlements[("standalone", "arm64")] = changed
                with self.assertRaisesRegex(ValueError, "Unexpected signed entitlements"):
                    support.verify_package_entitlements(Path("expanded"))

    def test_exception_on_plugin_bundle_is_rejected(self):
        for kind in ("au", "vst3"):
            with self.subTest(kind=kind):
                self.entitlements[(kind, "x86_64")] = {support.HOSTING_ENTITLEMENT: True}
                with self.assertRaisesRegex(ValueError, "Unexpected signed entitlements"):
                    support.verify_entitlements(Path(support.FORMATS[kind].name), kind)

    def test_one_slice_without_hardened_runtime_is_rejected(self):
        self.runtime_missing.add(("standalone", "x86_64"))
        with self.assertRaisesRegex(ValueError, "Hardened Runtime missing"):
            support.verify_package_entitlements(Path("expanded"))


class NotaryHistoryTests(unittest.TestCase):
    candidate = "LIBERTY-arrangia-macOS-Universal-v0.4.0-CANDIDATE-NOT-FOR-DISTRIBUTION.pkg"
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
