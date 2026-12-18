"""Qualification failures must never expose a payload to the signing stage."""
import copy
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import plistlib
import stat
import struct
import tempfile
import unittest
from unittest import mock
import zipfile

MODULE = Path(__file__).resolve().parents[1] / "import_validated.py"
SPEC = importlib.util.spec_from_file_location("arrangia_import_validated", MODULE)
importer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(importer)


def api_responses(manifest, platform="windows"):
    repo = {"id": 1496084522, "full_name": manifest["source_repository"]}
    prefix = f"repos/{repo['full_name']}/actions/"
    responses = {}
    for expected in manifest["qualification_runs"].values():
        responses[prefix + f"runs/{expected['id']}"] = {
            "id": expected["id"], "name": expected["name"], "path": expected["workflow_path"],
            "repository": copy.deepcopy(repo), "head_repository": copy.deepcopy(repo),
            "head_sha": manifest["source_sha"], "head_branch": "main", "event": "push",
            "status": "completed", "conclusion": "success", "run_attempt": 1,
        }
    artifact = manifest["artifacts"][platform]
    responses[prefix + f"artifacts/{artifact['id']}"] = {
        "id": artifact["id"], "name": artifact["name"], "expired": False,
        "expires_at": "2099-01-01T00:00:00Z", "size_in_bytes": 1234,
        "workflow_run": {"id": manifest["qualification_runs"]["native"]["id"],
                         "head_sha": manifest["source_sha"], "head_branch": "main",
                         "repository_id": repo["id"], "head_repository_id": repo["id"]},
    }
    return responses


def pe_fixture(machine=0x8664):
    """Minimal PE32+ envelope for the architecture gate, never executed."""
    data = bytearray(512)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 60, 128)
    data[128:132] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", data, 132, machine, 1, 0, 0, 0, 240, 0)
    struct.pack_into("<H", data, 152, 0x20B)
    return bytes(data)


def windows_zip(extra=None, missing=None):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        payload = {
            "ARRANGIA.exe": pe_fixture(),
            "ArrangiaPluginScanner.exe": pe_fixture(),
            "ARRANGIA.vst3/Contents/x86_64-win/ARRANGIA.vst3": pe_fixture(),
            "ARRANGIA.vst3/Contents/Resources/moduleinfo.json":
                ('{"Name":"ARRANGIA","Version":"' + importer.load_manifest()["version"] + '",}').encode(),
            "INSTALLATION.md": b"Installation instructions\n",
            "JUCE-LICENSE.md": b"JUCE license\n",
            "Inter-FONT-LICENSE.txt": b"Inter license\n",
        }
        for path, data in payload.items():
            if path != missing:
                archive.writestr(path, data)
        if extra is not None:
            archive.writestr(extra, b"unapproved")
    stream.seek(0)
    return stream


class ImportGateTests(unittest.TestCase):
    def setUp(self):
        self.manifest = importer.load_manifest()

    def test_exact_run_and_artifact_qualify_but_foreign_metadata_fails(self):
        responses = api_responses(self.manifest)
        approved = importer.qualify_sources(self.manifest, "windows", responses.__getitem__)
        self.assertEqual(approved["artifact"]["id"], self.manifest["artifacts"]["windows"]["id"])
        native_id = self.manifest["qualification_runs"]["native"]["id"]
        native_key = next(k for k in responses if k.endswith(f"/{native_id}"))
        artifact_key = next(k for k in responses if "/artifacts/" in k)
        cases = [
            (native_key, "head_sha", "0" * 40),
            (native_key, "path", ".github/workflows/other.yml"),
            (native_key, "conclusion", "failure"),
            (native_key, "event", "pull_request"),
            (artifact_key, "expired", True),
            (artifact_key, "id", self.manifest["artifacts"]["windows"]["id"] + 1),
        ]
        for key, field, value in cases:
            with self.subTest(field=field):
                changed = copy.deepcopy(responses)
                changed[key][field] = value
                with self.assertRaises(importer.ImportRejected):
                    importer.qualify_sources(self.manifest, "windows", changed.__getitem__)
        changed = copy.deepcopy(responses)
        changed[artifact_key]["workflow_run"]["head_sha"] = "0" * 40
        with self.assertRaisesRegex(importer.ImportRejected, "exact qualified"):
            importer.qualify_sources(self.manifest, "windows", changed.__getitem__)

    def test_metadata_rejection_happens_before_any_import(self):
        responses = api_responses(self.manifest)
        next(value for key, value in responses.items() if "/artifacts/" in key)["expired"] = True
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaisesRegex(importer.ImportRejected, "expired"):
                importer.import_platform(self.manifest, "windows", root / "missing-input",
                                         root / "approved", responses.__getitem__)
            self.assertEqual(list(root.iterdir()), [])

    def test_wrong_archive_hash_is_rejected_before_zip_processing(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / self.manifest["artifacts"]["windows"]["filename"]
            path.write_bytes(b"not the approved build")
            with mock.patch.object(importer.zipfile, "ZipFile") as extractor:
                with self.assertRaisesRegex(importer.ImportRejected, "SHA256"):
                    importer.inspect_archive(path, "windows", self.manifest)
                extractor.assert_not_called()

    def test_traversal_links_and_foreign_payloads_are_rejected_before_extraction(self):
        expected = self.manifest["artifacts"]["windows"]
        link = zipfile.ZipInfo("outside-link")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for extra in ("../escape.exe", "C:/escape.exe", "ARRANGIA.vst3/../../escape", link, "another-product.exe"):
            with self.subTest(extra=str(extra)), zipfile.ZipFile(windows_zip(extra)) as archive:
                with self.assertRaises(importer.ImportRejected):
                    importer.validate_zip_members(archive, "windows", expected)
        with zipfile.ZipFile(windows_zip(missing="JUCE-LICENSE.md")) as archive:
            with self.assertRaisesRegex(importer.ImportRejected, "missing"):
                importer.validate_zip_members(archive, "windows", expected)

    def test_generated_moduleinfo_with_trailing_comma_is_preserved(self):
        stream = windows_zip()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "fixture.zip"
            path.write_bytes(stream.getvalue())
            fixture = copy.deepcopy(self.manifest)
            fixture["artifacts"]["windows"]["sha256"] = hashlib.sha256(stream.getvalue()).hexdigest()
            result = importer.inspect_archive(path, "windows", fixture)
            relative = "ARRANGIA.vst3/Contents/Resources/moduleinfo.json"
            with zipfile.ZipFile(stream) as archive:
                original = archive.read(relative)
            self.assertEqual(result["files"][relative]["sha256"], hashlib.sha256(original).hexdigest())
            self.assertEqual(result["binary_checks"]["ARRANGIA.exe"]["architecture"], "x86_64")

    def test_bundle_version_and_au_identity_must_match_the_pin(self):
        info = {"CFBundleIdentifier": self.manifest["bundle_identifier"], "CFBundleName": "ARRANGIA",
                "CFBundleExecutable": "ARRANGIA", "CFBundleVersion": self.manifest["version"],
                "CFBundleShortVersionString": self.manifest["version"], "CFBundlePackageType": "BNDL",
                "AudioComponents": [copy.deepcopy(self.manifest["audio_unit"])]}
        importer.inspect_mac_plist(plistlib.dumps(info), "ARRANGIA.component", self.manifest)
        info["CFBundleShortVersionString"] = "0.0.0"
        with self.assertRaisesRegex(importer.ImportRejected, "version"):
            importer.inspect_mac_plist(plistlib.dumps(info), "ARRANGIA.component", self.manifest)
        info["CFBundleShortVersionString"] = self.manifest["version"]
        info["AudioComponents"][0]["subtype"] = "Other"
        with self.assertRaisesRegex(importer.ImportRejected, "AU"):
            importer.inspect_mac_plist(plistlib.dumps(info), "ARRANGIA.component", self.manifest)

    def test_windows_arm64_and_truncated_pe_are_not_x64_binaries(self):
        self.assertEqual(importer.inspect_pe(pe_fixture()), "x86_64")
        for binary in (pe_fixture(0xAA64), pe_fixture(0x14C), pe_fixture()[:200]):
            with self.subTest(size=len(binary)), self.assertRaises(importer.ImportRejected):
                importer.inspect_pe(binary)

    def test_cli_has_no_missing_token_or_offline_escape_hatch(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(importer.ImportRejected, "GH_TOKEN"):
                importer.GitHubAPI()
        with mock.patch("sys.stderr", new_callable=io.StringIO), self.assertRaises(SystemExit) as result:
            importer.main(["--platform", "windows", "--qualify-only", "--offline"])
        self.assertEqual(result.exception.code, 2)

    def test_release_version_mismatch_blocks_before_api_or_extraction(self):
        with mock.patch.object(importer, "GitHubAPI") as api, \
                mock.patch.object(importer, "import_platform") as extract, \
                mock.patch("sys.stderr", new_callable=io.StringIO) as errors:
            result = importer.main(["--platform", "macos", "--qualify-only",
                                    "--expected-version", "0.0.0"])
        self.assertEqual(result, 1)
        self.assertIn("complete qualified pin", errors.getvalue())
        api.assert_not_called()
        extract.assert_not_called()


if __name__ == "__main__":
    unittest.main()
