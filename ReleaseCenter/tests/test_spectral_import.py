"""Exercise the trust boundaries before a Spectral binary can reach signing."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import stat
import struct
import subprocess
import tempfile
import unittest
from unittest import mock
import zipfile

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("spectral_import", root / "import_spectral.py")
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)
qualification_spec = importlib.util.spec_from_file_location("spectral_qualification", root / "qualify_spectral.py")
qualification = importlib.util.module_from_spec(qualification_spec)
qualification_spec.loader.exec_module(qualification)
item = json.loads((root / "catalog.json").read_text())["spectral-studio"]

# Historical evidence remains a test fixture after the catalog moves to 0.1.2.
legacy_qualification = {
    "run_conclusion": "failure",
    "successful_jobs": {
        "Audio regression tests": 151643266119,
        "Interface and real audio workflow": 151643405140,
        "Windows x64 VST3 Standalone": 151643979727,
    },
    "unrelated_failure_job": 151643979679,
    "unrelated_failure_step": "Package macOS bundles",
    "failure_log_contains": "lipo: unknown architecture specification flag",
}


def green_release_fixture():
    candidate = copy.deepcopy(item)
    candidate.pop("qualification_mode", None)
    candidate.pop("macos_qualification", None)
    candidate.update(version="0.1.2", source_ref="a" * 40, windows_source_ref="a" * 40,
                     qualification_runs=[100], windows_source_run=100,
                     windows_qualification={"run_conclusion": "success"},
                     macos_distribution_artifact=101, windows_distribution_artifact=102,
                     macos_distribution_digest="sha256:" + "b" * 64,
                     windows_distribution_digest="sha256:" + "c" * 64)
    return candidate


def split_release_fixture():
    candidate = green_release_fixture()
    candidate.update(qualification_mode=qualification.SPLIT_012_MODE,
                     source_ref=qualification.SPLIT_012_MAC_SHA,
                     windows_source_ref=qualification.SPLIT_012_WINDOWS_SHA,
                     qualification_runs=[qualification.SPLIT_012_MAC_RUN],
                     windows_source_run=qualification.SPLIT_012_WINDOWS_RUN,
                     macos_qualification=copy.deepcopy(qualification.SPLIT_012_MAC_QUALIFICATION),
                     windows_qualification={"run_conclusion": "success", "successful_jobs": {
                         "Audio regression tests": 201, "Interface and real audio workflow": 202,
                         "Windows x64 VST3 Standalone": 203}})
    return candidate


def split_source_difference_fixture():
    comparison = {"status": "ahead", "ahead_by": 1, "behind_by": 0, "files": []}
    trees = [{"truncated": False, "tree": [
        {"path": "Source/PluginProcessor.cpp", "mode": "100644", "type": "blob", "sha": "d" * 40}]} for _ in range(2)]
    for path, hashes in qualification.SPLIT_012_REVIEWED_BLOBS.items():
        comparison["files"].append({"filename": path, "status": "modified", "sha": hashes[1],
                                    "patch": "+" + qualification.SPLIT_012_CMAKE_ADDITION if path == "CMakeLists.txt" else "reviewed CI selection"})
        for index, tree in enumerate(trees):
            tree["tree"].append({"path": path, "mode": "100644", "type": "blob", "sha": hashes[index]})
    return comparison, trees


class SpectralImportTests(unittest.TestCase):
    def test_windows_manifest_checks_its_exact_platform_source_pin(self):
        candidate = green_release_fixture()
        manifest = {"schema": 1, "product": candidate["product_name"], "version": candidate["version"],
                    "source_repo": candidate["repository"], "source_sha": candidate["windows_source_ref"],
                    "build_run": candidate["windows_source_run"], "platform": "Windows", "architecture": "x64"}
        adapter.check_manifest(manifest, candidate, "windows")
        manifest["source_sha"] = "d" * 40
        with self.assertRaises(RuntimeError):
            adapter.check_manifest(manifest, candidate, "windows")

    def test_exact_source_metadata_and_rejection_of_wrong_builds(self):
        manifest = {"schema": 1, "product": item["product_name"], "version": item["version"],
                    "source_repo": item["repository"], "source_sha": item["source_ref"],
                    "build_run": item["qualification_runs"][0], "platform": "macOS", "architecture": "universal"}
        adapter.check_manifest(manifest, item, "macos")
        for key, wrong in {"source_repo": "other/repository", "source_sha": "0" * 40,
                           "build_run": 1, "version": "0.1.0", "platform": "Windows",
                           "architecture": "arm64"}.items():
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                candidate = copy.deepcopy(manifest)
                candidate[key] = wrong
                adapter.check_manifest(candidate, item, "macos")

    def test_archive_digest_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "source.zip"
            checksums = Path(directory) / "SHA256SUMS"
            with zipfile.ZipFile(archive, "w") as stream:
                stream.writestr("Liberty-Spectral-Studio/BUILD.json", "{}")
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            checksums.write_text(f"{digest}  source.zip\n")
            self.assertEqual(adapter.check_archive(archive, checksums), digest)
            with archive.open("ab") as stream:
                stream.write(b"tampered")
            with self.assertRaisesRegex(RuntimeError, "SHA256 mismatch"):
                adapter.check_archive(archive, checksums)

    def test_zip_path_escape_and_symlink_are_rejected_before_extraction(self):
        for name, symlink in [("../outside", False), ("/absolute", False),
                              ("Liberty-Spectral-Studio/../escape", False),
                              ("C:\\Windows\\outside", False),
                              ("Liberty-Spectral-Studio/link", True)]:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                archive = Path(directory) / "source.zip"
                checksums = Path(directory) / "SHA256SUMS"
                with zipfile.ZipFile(archive, "w") as stream:
                    info = zipfile.ZipInfo(name)
                    if symlink:
                        info.create_system = 3
                        info.external_attr = (stat.S_IFLNK | 0o777) << 16
                    stream.writestr(info, "payload")
                checksums.write_text(f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  source.zip\n")
                with self.assertRaises(RuntimeError):
                    adapter.check_archive(archive, checksums)

    def test_actual_pe_machine_field_requires_x64(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "native.exe"
            header = bytearray(64)
            header[:2] = b"MZ"
            struct.pack_into("<I", header, 0x3C, 64)
            binary.write_bytes(header + b"PE\x00\x00\x64\x86")
            adapter.verify_windows_binary(binary)
            binary.write_bytes(header + b"PE\x00\x00\x4c\x01")
            with self.assertRaisesRegex(RuntimeError, "not x86-64"):
                adapter.verify_windows_binary(binary)

    def test_windows_exception_requires_every_exact_green_job_and_only_reviewed_failure(self):
        approved = legacy_qualification
        jobs = [{"name": name, "id": job_id, "status": "completed", "conclusion": "success"}
                for name, job_id in approved["successful_jobs"].items()]
        jobs.append({"name": "macOS universal AU VST3 Standalone", "id": approved["unrelated_failure_job"],
                     "status": "completed", "conclusion": "failure", "steps": [
                         {"name": "Build plugins and standalone editor", "conclusion": "success"},
                         {"name": "Record exact source metadata for the Release Center", "conclusion": "success"},
                         {"name": "Package macOS bundles", "conclusion": "failure"}]})
        qualification.verify_windows_jobs(jobs, approved)
        for index in range(3):
            candidate = copy.deepcopy(jobs)
            candidate[index]["conclusion"] = "failure"
            with self.subTest(job=index), self.assertRaises(RuntimeError):
                qualification.verify_windows_jobs(candidate, approved)
        candidate = copy.deepcopy(jobs)
        candidate[-1]["steps"][0]["conclusion"] = "failure"
        with self.assertRaises(RuntimeError):
            qualification.verify_windows_jobs(candidate, approved)
        candidate = copy.deepcopy(jobs)
        candidate[2]["id"] += 1
        with self.assertRaises(RuntimeError):
            qualification.verify_windows_jobs(candidate, approved)

    def test_new_release_requires_one_shared_successful_source_run(self):
        approved = green_release_fixture()
        qualification.validate_source_pins(approved)
        for field, wrong in {
            "windows_source_ref": "d" * 40, "windows_source_run": 101,
            "qualification_runs": [100, 101], "source_ref": "main",
            "windows_qualification": legacy_qualification,
        }.items():
            candidate = copy.deepcopy(approved)
            candidate[field] = wrong
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                qualification.validate_source_pins(candidate)

    def test_historical_exception_remains_bound_to_original_0_1_1(self):
        candidate = green_release_fixture()
        candidate.update(version="0.1.1", source_ref=qualification.LEGACY_MAC_SHA,
                         windows_source_ref=qualification.LEGACY_WINDOWS_SHA,
                         qualification_runs=[49288498805], windows_source_run=49286734667,
                         windows_qualification=legacy_qualification)
        qualification.validate_source_pins(candidate)
        candidate["windows_source_ref"] = "d" * 40
        with self.assertRaisesRegex(RuntimeError, "historical"):
            qualification.validate_source_pins(candidate)

    def test_reviewed_0_1_2_split_requires_the_exact_pins_and_mac_evidence(self):
        approved = split_release_fixture()
        qualification.validate_source_pins(approved)
        for field, wrong in {
            "version": "0.1.3", "source_ref": "d" * 40, "windows_source_run": 101,
            "macos_qualification": {"run_conclusion": "success"},
            "windows_qualification": {"run_conclusion": "failure"},
        }.items():
            candidate = copy.deepcopy(approved)
            candidate[field] = wrong
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                qualification.validate_source_pins(candidate)

    def test_preserved_0_1_2_mac_allows_only_the_reviewed_windows_build_failure(self):
        approved = qualification.SPLIT_012_MAC_QUALIFICATION
        jobs = [{"name": name, "id": job_id, "status": "completed", "conclusion": "success"}
                for name, job_id in approved["successful_jobs"].items()]
        jobs.append({"name": "Windows x64 VST3 Standalone", "id": approved["unrelated_failure_job"],
                     "status": "completed", "conclusion": "failure", "steps": [
                         {"name": "Install WebView2 build SDK", "conclusion": "success"},
                         {"name": "Configure Windows", "conclusion": "success"},
                         {"name": "Build plugins and standalone editor", "conclusion": "failure"}]})
        qualification.verify_012_mac_jobs(jobs)
        candidate = copy.deepcopy(jobs)
        candidate[0]["id"] += 1
        with self.assertRaises(RuntimeError):
            qualification.verify_012_mac_jobs(candidate)
        candidate = copy.deepcopy(jobs)
        candidate[-1]["steps"][0]["conclusion"] = "failure"
        with self.assertRaises(RuntimeError):
            qualification.verify_012_mac_jobs(candidate)

    def test_corrected_windows_run_requires_only_its_three_exact_successful_jobs(self):
        required = split_release_fixture()["windows_qualification"]["successful_jobs"]
        jobs = [{"name": name, "id": job_id, "status": "completed", "conclusion": "success"}
                for name, job_id in required.items()]
        qualification.verify_exact_successful_jobs(jobs, required)
        for index in range(3):
            candidate = copy.deepcopy(jobs)
            candidate[index]["conclusion"] = "skipped"
            with self.assertRaises(RuntimeError):
                qualification.verify_exact_successful_jobs(candidate, required)
        with self.assertRaises(RuntimeError):
            qualification.verify_exact_successful_jobs(jobs + [jobs[0]], required)

    def test_windows_only_correction_requires_reviewed_blobs_and_other_product_files_unchanged(self):
        comparison, trees = split_source_difference_fixture()
        qualification.verify_012_source_difference(comparison, *trees)
        changed_tree = copy.deepcopy(trees)
        changed_tree[1]["tree"][0]["sha"] = "e" * 40
        with self.assertRaisesRegex(RuntimeError, "Product source changed"):
            qualification.verify_012_source_difference(comparison, *changed_tree)
        changed_diff = copy.deepcopy(comparison)
        changed_diff["files"][0]["patch"] += "\n+set(CMAKE_OSX_DEPLOYMENT_TARGET 14.0)"
        with self.assertRaisesRegex(RuntimeError, "CMake changed"):
            qualification.verify_012_source_difference(changed_diff, *trees)
        changed_diff = copy.deepcopy(comparison)
        changed_diff["files"][1]["sha"] = "e" * 40
        with self.assertRaisesRegex(RuntimeError, "reviewed file blobs"):
            qualification.verify_012_source_difference(changed_diff, *trees)
        changed_tree = copy.deepcopy(trees)
        changed_tree[1]["truncated"] = True
        with self.assertRaisesRegex(RuntimeError, "Truncated"):
            qualification.verify_012_source_difference(comparison, *changed_tree)

    def test_split_provenance_records_actual_platform_run_conclusions(self):
        approved = split_release_fixture()
        mac = adapter.source_qualification(approved, "macos")
        windows = adapter.source_qualification(approved, "windows")
        self.assertEqual(mac, qualification.SPLIT_012_MAC_QUALIFICATION)
        self.assertEqual(mac["run_conclusion"], "failure")
        self.assertEqual(windows["run_conclusion"], "success")
        self.assertNotIn("macOS universal AU VST3 Standalone", windows["successful_jobs"])

    def test_shared_run_requires_all_four_jobs_successful_and_complete(self):
        jobs = [{"name": name, "status": "completed", "conclusion": "success"}
                for name in qualification.REQUIRED_JOBS]
        qualification.verify_successful_jobs(jobs)
        for index in range(len(jobs)):
            for state in ("failure", "cancelled", "skipped", None):
                candidate = copy.deepcopy(jobs)
                candidate[index]["conclusion"] = state
                with self.subTest(index=index, state=state), self.assertRaises(RuntimeError):
                    qualification.verify_successful_jobs(candidate)
        for candidate in (jobs[:-1], jobs + [jobs[0]], jobs[:-1] + [jobs[0]]):
            with self.assertRaises(RuntimeError):
                qualification.verify_successful_jobs(candidate)

    def test_shared_green_run_qualifies_both_exact_artifacts_without_failure_exception(self):
        approved = green_release_fixture()
        prefix = f"repos/{approved['repository']}"
        run = {"id": 100, "head_sha": approved["source_ref"], "head_branch": "main", "event": "push",
               "repository": {"full_name": approved["repository"]},
               "head_repository": {"full_name": approved["repository"]},
               "path": ".github/workflows/build.yml", "name": "Build and verify",
               "status": "completed", "conclusion": "success"}
        jobs = [{"name": name, "status": "completed", "conclusion": "success"}
                for name in qualification.REQUIRED_JOBS]
        responses = {f"{prefix}/actions/runs/100": run,
                     f"{prefix}/actions/runs/100/jobs?per_page=100": {"total_count": 4, "jobs": jobs}}
        for platform, name in (("macos", "Liberty-Spectral-Studio-macOS-universal"),
                               ("windows", "Liberty-Spectral-Studio-Windows-x64")):
            artifact_id = approved[f"{platform}_distribution_artifact"]
            responses[f"{prefix}/actions/artifacts/{artifact_id}"] = {
                "id": artifact_id, "expired": False, "name": name,
                "workflow_run": {"id": 100, "head_sha": approved["source_ref"], "head_branch": "main"},
                "digest": approved[f"{platform}_distribution_digest"],
            }
        with mock.patch.object(qualification, "request", side_effect=lambda endpoint: responses[endpoint]) as request, \
                mock.patch("builtins.print"):
            qualification.qualify(approved)
            self.assertEqual(request.call_count, 4)
        responses[f"{prefix}/actions/artifacts/102"]["expired"] = True
        with mock.patch.object(qualification, "request", side_effect=lambda endpoint: responses[endpoint]), \
                mock.patch("builtins.print"):
            with self.assertRaisesRegex(RuntimeError, "Unapproved Spectral artifact"):
                qualification.qualify(approved)

    def test_new_payload_does_not_require_or_copy_scripts(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source"
            (source / "docs").mkdir(parents=True)
            for name in ("README.md", "BUILD.json", "docs/guide.md"):
                (source / name).write_text(name, encoding="utf-8")
            extras = Path(directory) / "extras"
            adapter.copy_extras(source, extras, "0.1.2")
            self.assertEqual((extras / "docs/guide.md").read_text(), "docs/guide.md")
            self.assertFalse((extras / "scripts").exists())

    def test_new_payload_rejects_retired_demucs_helpers(self):
        for name in ("install-stem-engine.py", "stem_engine.py"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                source = Path(directory) / "source"
                (source / "scripts").mkdir(parents=True)
                (source / "scripts" / name).write_text("retired", encoding="utf-8")
                with self.assertRaisesRegex(RuntimeError, "Retired Demucs helper"):
                    adapter.copy_extras(source, Path(directory) / "extras", "0.1.2")

    def test_mac_upgrade_cleanup_removes_only_retired_packaged_helpers(self):
        with tempfile.TemporaryDirectory() as directory:
            volume = Path(directory)
            scripts = volume / "Library/Application Support/Liberty Music Software/Liberty Spectral Studio/scripts"
            scripts.mkdir(parents=True)
            for name in ("install-stem-engine.py", "stem_engine.py", "keep.txt"):
                (scripts / name).write_text(name, encoding="utf-8")
            user_engine = volume / "Users/example/Library/LibertyMusicSoftware/SpectralStudio/stem-engine"
            user_engine.mkdir(parents=True)
            (user_engine / "keep.txt").write_text("private", encoding="utf-8")
            subprocess.run(["bash", str(root / "macos/spectral-installer-scripts/postinstall"), "", "/", str(volume)],
                           check=True)
            self.assertEqual([path.name for path in scripts.iterdir()], ["keep.txt"])
            self.assertEqual((user_engine / "keep.txt").read_text(), "private")


if __name__ == "__main__":
    unittest.main()
