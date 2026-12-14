"""Exercise the trust boundaries before a Spectral binary can reach signing."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import stat
import struct
import tempfile
import unittest
import zipfile

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("spectral_import", root / "import_spectral.py")
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)
qualification_spec = importlib.util.spec_from_file_location("spectral_qualification", root / "qualify_spectral.py")
qualification = importlib.util.module_from_spec(qualification_spec)
qualification_spec.loader.exec_module(qualification)
item = json.loads((root / "catalog.json").read_text())["spectral-studio"]


class SpectralImportTests(unittest.TestCase):
    def test_windows_manifest_keeps_its_own_original_source_pin(self):
        manifest = {"schema": 1, "product": item["product_name"], "version": item["version"],
                    "source_repo": item["repository"], "source_sha": item["windows_source_ref"],
                    "build_run": item["windows_source_run"], "platform": "Windows", "architecture": "x64"}
        adapter.check_manifest(manifest, item, "windows")
        manifest["source_sha"] = item["source_ref"]
        with self.assertRaises(RuntimeError):
            adapter.check_manifest(manifest, item, "windows")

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
        approved = item["windows_qualification"]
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


if __name__ == "__main__":
    unittest.main()
