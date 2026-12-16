"""Portable rejection and ordering tests; real signatures remain macOS gates.

No test contacts Apple or GitHub, signs a binary, or simulates a successful
native security inspection as production evidence.
"""
import copy
import hashlib
import io
import json
from pathlib import Path
import stat
import sys
import tempfile
import types
import unittest
from unittest import mock
import warnings
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import resume_candidate as resume

SUBMISSION = "12345678-1234-4234-8234-123456789abc"


class ReleaseQualificationTests(unittest.TestCase):
    def setUp(self):
        repository = {"full_name": resume.REPOSITORY, "id": resume.REPOSITORY_ID}
        self.run = {"id": resume.RELEASE_RUN, "head_sha": resume.RELEASE_SHA,
                    "head_branch": "main", "event": "push", "run_attempt": 1,
                    "status": "completed", "conclusion": "failure",
                    "name": "ARRANGIA — installers from validated v0.5.0",
                    "path": ".github/workflows/arrangia-installers.yml",
                    "repository": repository, "head_repository": dict(repository)}
        passed = ["Require exact green source runs and unexpired Mac artifact",
                  "Download the exact validated Mac archive",
                  "Verify hashes, versions, architectures and ad-hoc signatures",
                  "Validate the unsigned installer without Apple secrets",
                  "Install on the disposable Mac runner and compare the payload",
                  "Retain import, installation and notarization evidence"]
        self.job = {"id": resume.RELEASE_JOB, "run_id": resume.RELEASE_RUN,
                    "run_attempt": 1, "head_sha": resume.RELEASE_SHA,
                    "status": "completed", "conclusion": "failure",
                    "name": "Import, package and notarize the validated universal binaries",
                    "steps": [{"name": name, "conclusion": "success"} for name in passed] + [
                        {"name": "Sign, submit once to Apple, staple and verify", "conclusion": "failure"},
                        {"name": "Retain only the Apple-Accepted final installer", "conclusion": "skipped"}]}
        self.artifact = {"id": resume.ARTIFACT_ID, "name": resume.ARTIFACT_NAME,
                         "size_in_bytes": resume.ARTIFACT_SIZE,
                         "digest": "sha256:" + resume.ARTIFACT_SHA256,
                         "expired": False, "expires_at": "2099-01-01T00:00:00Z",
                         "workflow_run": {"id": resume.RELEASE_RUN, "head_sha": resume.RELEASE_SHA,
                                          "head_branch": "main", "repository_id": resume.REPOSITORY_ID,
                                          "head_repository_id": resume.REPOSITORY_ID}}

    def fetch(self, path):
        if "/runs/" in path:
            return self.run
        if "/jobs/" in path:
            return self.job
        if "/artifacts/" in path:
            return self.artifact
        self.fail("Unexpected qualification endpoint")

    def test_exact_failed_attempt_is_qualified(self):
        self.assertTrue(resume.qualify_release(self.fetch)["qualified"])

    def test_other_commit_rerun_or_unqualified_artifact_is_rejected(self):
        changes = [("run", "head_sha", "0" * 40), ("run", "run_attempt", 2),
                   ("run", "conclusion", "success"), ("run", "event", "pull_request"),
                   ("job", "head_sha", "0" * 40), ("job", "conclusion", "success"),
                   ("artifact", "expired", True), ("artifact", "digest", "sha256:" + "0" * 64),
                   ("artifact", "expires_at", "2000-01-01T00:00:00Z")]
        for attribute, field, value in changes:
            with self.subTest(attribute=attribute, field=field):
                target = getattr(self, attribute)
                previous = target[field]
                target[field] = value
                with self.assertRaises((ValueError, KeyError)):
                    resume.qualify_release(self.fetch)
                target[field] = previous

    def test_failed_install_gate_or_foreign_artifact_origin_is_rejected(self):
        self.job["steps"][4]["conclusion"] = "failure"
        with self.assertRaisesRegex(ValueError, "qualification did not pass"):
            resume.qualify_release(self.fetch)
        self.job["steps"][4]["conclusion"] = "success"
        self.artifact["workflow_run"]["head_repository_id"] = 1
        with self.assertRaisesRegex(ValueError, "provenance"):
            resume.qualify_release(self.fetch)

    def test_changed_binary_pin_is_rejected(self):
        with mock.patch.object(resume.support, "digest", return_value="0" * 64):
            with self.assertRaisesRegex(ValueError, "pin changed"):
                resume.load_pin()


class ArchiveTests(unittest.TestCase):
    def archive(self, extra=None):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr(resume.CANDIDATE_RELATIVE.as_posix(), b"signed candidate")
            archive.writestr("approved/source-manifest.json", b"{}")
            if extra is not None:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)
                    archive.writestr(extra, b"unexpected")
        buffer.seek(0)
        return zipfile.ZipFile(buffer)

    def test_expected_evidence_roots_are_accepted(self):
        with self.archive() as archive:
            resume.validate_archive_members(archive)

    def test_traversal_absolute_paths_duplicates_and_symlinks_are_rejected(self):
        symbolic = zipfile.ZipInfo("approved/link")
        symbolic.create_system = 3
        symbolic.external_attr = (stat.S_IFLNK | 0o777) << 16
        for name in ("../escape", "/escape", "approved/../escape", "approved\\escape",
                     "approved/source-manifest.json", symbolic):
            with self.subTest(name=str(name)), self.archive(name) as archive:
                with self.assertRaises(ValueError):
                    resume.validate_archive_members(archive)


class CandidateCase(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.package = self.root / resume.CANDIDATE_NAME
        self.package.write_bytes(b"Exact immutable signed PKG test bytes")
        for name, value in (("CANDIDATE_SIZE", self.package.stat().st_size),
                            ("CANDIDATE_SHA256", hashlib.sha256(self.package.read_bytes()).hexdigest())):
            patcher = mock.patch.object(resume, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.evidence = self.root / "evidence"
        self.evidence.mkdir()
        patcher = mock.patch("sys.stdout", new_callable=io.StringIO)
        patcher.start()
        self.addCleanup(patcher.stop)


class CandidateTests(CandidateCase):
    def test_candidate_byte_change_or_wrong_filename_is_rejected(self):
        resume.verify_candidate(self.package)
        contents = self.package.read_bytes()
        self.package.write_bytes(b"X" + contents[1:])
        with self.assertRaisesRegex(ValueError, "exact pinned PKG"):
            resume.verify_candidate(self.package)
        self.package.write_bytes(contents)
        replacement = self.package.with_name("other.pkg")
        self.package.rename(replacement)
        with self.assertRaises(ValueError):
            resume.verify_candidate(replacement)

    def test_existing_submission_evidence_blocks_candidate_recovery(self):
        staged = self.root / "staged"
        candidate = staged / resume.CANDIDATE_RELATIVE
        candidate.parent.mkdir(parents=True)
        candidate.write_bytes(self.package.read_bytes())
        source = {"approved_build_sha256": resume.PIN_SHA256, "source_sha": resume.SOURCE_SHA}
        contents = json.dumps(source).encode()
        for relative in ("approved/source-manifest.json", "release-evidence/macOS/sign/source-manifest.json",
                         "release-evidence/macOS/unsigned/source-manifest.json"):
            path = staged / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents)
        for relative, value in {
            "sign/process-result.json": {"mode": "sign", "exit_code": 1},
            "unsigned/process-result.json": {"mode": "unsigned", "exit_code": 0},
            "install/process-result.json": {"exit_code": 0},
            "install/installed-files.json": {"status": "passed"},
            "sign/package-structure.json": {"status": "passed"},
            "sign/package-entitlements-before-notary.json": {"status": "passed"},
            "sign/approved-unchanged.json": {"status": "passed"},
        }.items():
            resume.write_json(staged / "release-evidence/macOS" / relative, value)
        with mock.patch.object(resume, "SOURCE_MANIFEST_SHA256", hashlib.sha256(contents).hexdigest()):
            resume.verify_frozen_evidence(staged)
            (candidate.parent / "notary-submission-id.txt").write_text(SUBMISSION)
            with self.assertRaisesRegex(ValueError, "already has submission"):
                resume.verify_frozen_evidence(staged)


class FakeNotary:
    def __init__(self, evidence):
        self.evidence = evidence
        self.operations = []
        self.history_blocked = False
        self.submit_error = False
        self.accepted = True
        self.log_hash = None
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.closed = True

    def verify_team(self, *_args, **_kwargs):
        self.operations.append("team")

    def require_history(self, *_args, **_kwargs):
        self.operations.append("history")
        if self.history_blocked:
            raise RuntimeError("Existing Apple submission")

    def run(self, operation, arguments, output_path, error_path, timeout):
        self.operations.append(operation)
        if operation == "submit":
            response = {"id": SUBMISSION}
            resume.write_json(output_path, response)
            if self.submit_error:
                error = RuntimeError("Upload transport failed after an ID was returned")
                error.response = response
                raise error
            return response
        if operation == "wait":
            if (self.evidence / "notary-submission-id.txt").read_text().strip() != SUBMISSION:
                raise AssertionError("ID was not persisted before waiting")
            return {"id": SUBMISSION, "status": "Accepted" if self.accepted else "Invalid"}
        if operation == "log":
            return {"jobId": SUBMISSION, "status": "Accepted", "archiveFilename": resume.CANDIDATE_NAME,
                    "sha256": self.log_hash or resume.CANDIDATE_SHA256}
        raise AssertionError("Unexpected Apple operation")


class SubmissionTests(CandidateCase):
    def test_history_blocks_submission_without_creating_attempt(self):
        api = FakeNotary(self.evidence)
        api.history_blocked = True
        with self.assertRaisesRegex(RuntimeError, "Existing"):
            resume.submit_once(api, self.package, self.evidence, 60)
        self.assertEqual(api.operations, ["team", "history"])
        self.assertFalse((self.evidence / "notary-submission-attempt.json").exists())

    def test_exactly_one_submit_and_id_is_durable_before_wait(self):
        api = FakeNotary(self.evidence)
        self.assertEqual(resume.submit_once(api, self.package, self.evidence, 60), SUBMISSION)
        self.assertEqual(api.operations, ["team", "history", "submit", "wait", "log"])
        with self.assertRaisesRegex(ValueError, "local submission attempt"):
            resume.submit_once(api, self.package, self.evidence, 60)
        self.assertEqual(api.operations.count("submit"), 1)

    def test_error_after_apple_id_keeps_id_and_never_retries(self):
        api = FakeNotary(self.evidence)
        api.submit_error = True
        with self.assertRaisesRegex(RuntimeError, "transport"):
            resume.submit_once(api, self.package, self.evidence, 60)
        self.assertEqual((self.evidence / "notary-submission-id.txt").read_text().strip(), SUBMISSION)
        self.assertEqual(api.operations, ["team", "history", "submit"])
        with self.assertRaises(ValueError):
            resume.submit_once(api, self.package, self.evidence, 60)

    def test_invalid_or_different_accepted_archive_is_rejected(self):
        api = FakeNotary(self.evidence)
        api.accepted = False
        with self.assertRaisesRegex(ValueError, "did not accept"):
            resume.submit_once(api, self.package, self.evidence, 60)
        self.assertNotIn("log", api.operations)

    def test_accepted_status_with_wrong_payload_hash_is_rejected(self):
        api = FakeNotary(self.evidence)
        api.log_hash = "0" * 64
        with self.assertRaisesRegex(ValueError, "exact signed candidate"):
            resume.submit_once(api, self.package, self.evidence, 60)
        self.assertEqual(api.operations.count("submit"), 1)


class PublicationTests(CandidateCase):
    def run_publication(self, bad_gatekeeper=False, changed_payload=False):
        prepared = self.root / "prepared"
        candidate = prepared / resume.CANDIDATE_RELATIVE
        candidate.parent.mkdir(parents=True)
        candidate.write_bytes(self.package.read_bytes())
        (prepared / "approved").mkdir()
        (prepared / "approved/source-manifest.json").write_text("{}")
        checked = {"status": "passed", "team_id": "AB12345678", "payload_sha256": {"signed": "unchanged"}}
        resume.write_json(prepared / "prepared.json", {
            "schema_version": 1, "status": "passed", "source_sha": resume.SOURCE_SHA,
            "approved_build_sha256": resume.PIN_SHA256,
            "source_manifest_sha256": resume.SOURCE_MANIFEST_SHA256,
            "candidate_sha256": resume.CANDIDATE_SHA256,
            "release_qualification": {"artifact_sha256": resume.ARTIFACT_SHA256}, "package_check": checked})
        api = FakeNotary(self.evidence)
        calls = []
        def native(arguments, *_args, **_kwargs):
            self.assertTrue(api.closed, "Private API context must be closed before stapling")
            calls.append(arguments[1:3])
            return "rejected" if bad_gatekeeper else "accepted\nsource=Notarized Developer ID\n"
        final_check = copy.deepcopy(checked)
        if changed_payload:
            final_check["payload_sha256"] = {"signed": "changed"}
        output = self.root / "output"
        with mock.patch.object(resume, "load_pin"), mock.patch.object(resume, "verify_frozen_evidence", return_value={}), \
             mock.patch.object(resume, "package_team", return_value="AB12345678"), \
             mock.patch.object(resume, "native_command", side_effect=native), \
             mock.patch.object(resume, "verify_package", return_value=final_check), \
             mock.patch.dict(sys.modules, {"notary_api": types.SimpleNamespace(NotaryAPI=lambda **_: api)}):
            if bad_gatekeeper or changed_payload:
                with self.assertRaises(ValueError):
                    resume.notarize(prepared, output, self.evidence, 60)
                self.assertFalse((output / resume.FINAL_NAME).exists())
            else:
                result = resume.notarize(prepared, output, self.evidence, 60)
                self.assertEqual(result["status"], "Accepted")
                self.assertEqual((output / resume.FINAL_NAME).read_bytes(), self.package.read_bytes())
                self.assertTrue((output / "ARRANGIA-macOS-provenance.json").exists())
        self.assertEqual(candidate.read_bytes(), self.package.read_bytes())
        self.assertEqual(api.operations.count("submit"), 1)
        self.assertEqual(calls[:2], [["stapler", "staple"], ["stapler", "validate"]])

    def test_final_name_appears_only_after_acceptance_ticket_and_security_gates(self):
        self.run_publication()

    def test_gatekeeper_rejection_never_publishes_qualified_filename(self):
        self.run_publication(bad_gatekeeper=True)

    def test_payload_change_after_stapling_never_publishes(self):
        self.run_publication(changed_payload=True)


if __name__ == "__main__":
    unittest.main()
