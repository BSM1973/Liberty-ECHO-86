"""Mocked credential, authorization and evidence-boundary tests; no Apple calls."""
import base64
import json
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from unittest import mock

import notary_api
from package_support import VERSION

CANDIDATE = f"LIBERTY-arrangia-macOS-Universal-v{VERSION}-CANDIDATE-NOT-FOR-DISTRIBUTION.pkg"
SUBMISSION = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"


def credentials():
    body = base64.b64encode(b"\x30" + bytes(range(1, 96))).decode()
    pem = "-----BEGIN PRIVATE KEY-----\n" + "\n".join(body[i:i + 64] for i in range(0, len(body), 64)) + "\n-----END PRIVATE KEY-----\n"
    return {
        "IOS_ASC_PRIVATE_KEY": pem, "IOS_ASC_KEY_ID": "DUMMYKEY01", "IOS_ASC_ISSUER_ID": "00000000-1111-2222-3333-444444444444",
        "IOS_TEAM_ID": "TEAMTEST01", "APPLE_NOTARY_TEAM_ID": "TEAMTEST01",
        "APPLE_NOTARY_APP_PASSWORD": 'dummy-apple-password-with-"quotes"', "APPLE_P12_PASSWORD": "dummy-p12-password",
        "PATH": "/usr/bin:/bin",
    }


class Transport:
    def __init__(self):
        self.calls = []
        self.keys = []
        self.responses = {
            "info": {"id": notary_api.REFERENCE_SUBMISSION_ID, "name": notary_api.REFERENCE_CANDIDATE, "status": "Accepted"},
            "history": {"history": []}, "submit": {"id": SUBMISSION, "message": "Upload complete"},
            "wait": {"id": SUBMISSION, "status": "Accepted"},
            "log": {"jobId": SUBMISSION, "status": "Accepted", "archiveFilename": CANDIDATE, "sha256": "a" * 64},
        }
        self.side_effect = None

    def __call__(self, command, **options):
        self.calls.append((command, options))
        self.keys.append(Path(command[command.index("--key") + 1]))
        if self.side_effect:
            return self.side_effect(command, options)
        operation = command[2]
        if operation == "log":
            Path(command[4]).write_text(json.dumps(self.responses["log"]))
            options["stdout"].write(b'{"message":"Log downloaded"}')
        else:
            options["stdout"].write(json.dumps(self.responses[operation]).encode())
        return subprocess.CompletedProcess(command, 0)


class NotaryAPITests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.proofs = self.root / "proofs"
        self.environment = credentials()
        self.transport = Transport()
        self.candidate = self.root / CANDIDATE
        self.candidate.write_bytes(b"Already signed, already qualified test candidate; never executed")

    def api(self, **changes):
        options = dict(expected_team_id="TEAMTEST01", proof_directory=self.proofs,
                       environ=self.environment, runner=self.transport, temp_root=self.root)
        options.update(changes)
        return notary_api.NotaryAPI(**options)

    def paths(self, operation):
        return self.proofs / (operation + ".json"), self.proofs / (operation + ".stderr.log")

    def authorize(self, api):
        api.verify_team(*self.paths("team"))
        return api.require_history(CANDIDATE, *self.paths("history"))

    def test_private_key_is_0600_outside_evidence_and_cleaned_on_success_and_failure(self):
        for fail in (False, True):
            with self.subTest(fail=fail):
                key = None
                try:
                    with self.api() as api:
                        api.verify_team(*self.paths("team"))
                        key = self.transport.keys[-1]
                        self.assertEqual(stat.S_IMODE(key.stat().st_mode), 0o600)
                        self.assertEqual(stat.S_IMODE(key.parent.stat().st_mode), 0o700)
                        self.assertFalse(key.is_relative_to(self.proofs))
                        self.assertEqual(key.read_text(), self.environment["IOS_ASC_PRIVATE_KEY"])
                        command, options = self.transport.calls[-1]
                        self.assertEqual(command[:3], ["/usr/bin/xcrun", "notarytool", "info"])
                        self.assertNotIn("--password", command)
                        self.assertNotIn("--apple-id", command)
                        self.assertNotIn("IOS_ASC_PRIVATE_KEY", options["env"])
                        self.assertNotIn("APPLE_P12_PASSWORD", options["env"])
                        self.assertNotIn("IOS_ASC_KEY_ID", options["env"])
                        if fail:
                            raise RuntimeError("Caller stopped before submission")
                except RuntimeError as error:
                    self.assertTrue(fail)
                    self.assertEqual(str(error), "Caller stopped before submission")
                self.assertIsNotNone(key)
                self.assertFalse(key.exists())
                self.assertFalse(key.parent.exists())
                self.assertFalse(any(path.suffix == ".p8" for path in self.proofs.rglob("*")))

    def test_invalid_or_mismatched_identifiers_are_rejected_before_credentials_are_written(self):
        for field, value in (("IOS_ASC_KEY_ID", "invalid-key"), ("IOS_ASC_ISSUER_ID", "not-a-uuid"),
                             ("IOS_TEAM_ID", "OTHERTM001"), ("APPLE_NOTARY_TEAM_ID", "OTHERTM001"),
                             ("IOS_ASC_PRIVATE_KEY", "not a private key"), ("IOS_TEAM_ID", "TEAM TEST01")):
            with self.subTest(field=field):
                env = {**self.environment, field: value}
                with self.assertRaises(notary_api.NotaryError) as error, self.api(environ=env):
                    self.fail("Invalid credentials were accepted")
                self.assertNotIn(value, str(error.exception))
                self.assertFalse(list(self.root.glob("arrangia-notary-private-*")))
        with self.assertRaises(notary_api.NotaryError), self.api(expected_team_id="OTHERTM001"):
            self.fail("Candidate signing team mismatch was accepted")
        self.assertEqual(self.transport.calls, [])

    def test_team_access_proof_requires_the_exact_old_arrangia_id_name_and_accepted_status(self):
        for field, value in (("id", SUBMISSION), ("name", CANDIDATE), ("status", "In Progress")):
            with self.subTest(field=field), self.api() as api:
                self.transport.responses["info"] = {"id": notary_api.REFERENCE_SUBMISSION_ID,
                    "name": notary_api.REFERENCE_CANDIDATE, "status": "Accepted", field: value}
                with self.assertRaises(notary_api.NotaryError):
                    api.verify_team(*self.paths("team"))
                with self.assertRaises(notary_api.NotaryError):
                    api.require_history(CANDIDATE, *self.paths("history"))
                with self.assertRaises(notary_api.NotaryError):
                    api.run("submit", [str(self.candidate)], *self.paths("submit"), 300)
        self.assertTrue(all(call[0][2] == "info" for call in self.transport.calls))

    def test_existing_history_gate_and_single_attempt_rule_cannot_be_bypassed(self):
        with self.api() as api:
            with self.assertRaises(notary_api.NotaryError):
                api.run("submit", [str(self.candidate)], *self.paths("submit"), 300)
            api.run("info", [notary_api.REFERENCE_SUBMISSION_ID], *self.paths("info"), 60)
            with self.assertRaises(notary_api.NotaryError):
                api.require_history(CANDIDATE, *self.paths("history"))
            api.verify_team(*self.paths("team"))
            for status in ("Accepted", "In Progress", "Rejected", "Unknown"):
                self.transport.responses["history"] = {"history": [{"id": SUBMISSION, "name": CANDIDATE, "status": status}]}
                with self.subTest(status=status), self.assertRaises(notary_api.NotaryError):
                    api.require_history(CANDIDATE, *self.paths("history"))
                with self.assertRaises(notary_api.NotaryError):
                    api.run("submit", [str(self.candidate)], *self.paths("submit"), 300)
            self.transport.responses["history"] = {"history": [{"id": SUBMISSION, "name": CANDIDATE, "status": "Invalid"}]}
            authorized = api.require_history(CANDIDATE, *self.paths("history"))
            self.assertEqual(authorized["previous_invalid_ids"], [SUBMISSION])
            response = api.run("submit", [str(self.candidate)], *self.paths("submit"), 300)
            self.assertEqual(response["id"], SUBMISSION)
            self.assertEqual(json.loads(self.paths("submit")[0].read_text())["id"], SUBMISSION)
            with self.assertRaises(notary_api.NotaryError):
                api.run("submit", [str(self.candidate)], *self.paths("submit-again"), 300)
        self.assertEqual(sum(call[0][2] == "submit" for call in self.transport.calls), 1)

    def test_secret_redaction_applies_to_json_escaped_errors_and_actual_log_capture(self):
        def echo(command, options):
            operation = command[2]
            payload = {**self.transport.responses[operation], "echo": self.environment["IOS_ASC_PRIVATE_KEY"],
                       "identifier": self.environment["IOS_ASC_KEY_ID"], "issuer": self.environment["IOS_ASC_ISSUER_ID"]}
            if operation == "log":
                private_log = Path(command[4])
                self.assertFalse(private_log.is_relative_to(self.proofs))
                self.assertFalse(private_log.exists(), "Apple log must create its destination, matching the validated CLI flow")
                self.assertEqual(stat.S_IMODE(private_log.parent.stat().st_mode), 0o700)
                private_log.write_text(json.dumps(payload))
                options["stdout"].write(json.dumps({"message": "Downloaded to " + str(private_log)}).encode())
            else:
                options["stdout"].write(json.dumps(payload).encode())
            options["stderr"].write(("Auth usage: " + json.dumps(self.environment["APPLE_NOTARY_APP_PASSWORD"]) + " " +
                                     self.environment["IOS_TEAM_ID"]).encode())
            return subprocess.CompletedProcess(command, 0)
        self.transport.side_effect = echo
        with self.api() as api:
            response = api.run("log", [SUBMISSION], *self.paths("log"), 60)
            self.assertEqual(response["jobId"], SUBMISSION)
            self.assertEqual(response["archiveFilename"], CANDIDATE)
            self.assertEqual(response["echo"], "[REDACTED]")
            self.assertEqual(response["identifier"], "[REDACTED]")
            self.assertEqual(response["issuer"], "[REDACTED]")
            combined = "\n".join(path.read_text() for path in self.proofs.iterdir())
            for field in ("IOS_ASC_PRIVATE_KEY", "IOS_ASC_KEY_ID", "IOS_ASC_ISSUER_ID", "IOS_TEAM_ID", "APPLE_NOTARY_APP_PASSWORD"):
                self.assertNotIn(self.environment[field].strip(), combined)
            self.assertNotIn("BEGIN PRIVATE KEY", combined)
            self.assertNotIn("arrangia-notary-private-", combined)
            self.assertIn("Log response", combined.replace("log response", "Log response"))

    def test_timeout_preserves_sanitized_submission_id_and_never_retries(self):
        def timeout(command, options):
            if command[2] != "submit":
                options["stdout"].write(json.dumps(self.transport.responses[command[2]]).encode())
                return subprocess.CompletedProcess(command, 0)
            options["stdout"].write(json.dumps({"id": SUBMISSION, "message": self.environment["IOS_ASC_PRIVATE_KEY"]}).encode())
            raise subprocess.TimeoutExpired(command, options["timeout"])
        self.transport.side_effect = timeout
        with self.api() as api:
            self.authorize(api)
            with self.assertRaises(notary_api.NotaryError) as caught:
                api.run("submit", [str(self.candidate)], *self.paths("submit"), 300)
            error = caught.exception
            self.assertTrue(error.timed_out)
            self.assertEqual(error.returncode, 124)
            self.assertEqual(error.response["id"], SUBMISSION)
            self.assertEqual(json.loads(self.paths("submit")[0].read_text())["message"], "[REDACTED]")
            self.assertIn("do not resubmit", self.paths("submit")[1].read_text())
            self.assertNotIn(self.environment["IOS_ASC_KEY_ID"], str(error))
            with self.assertRaises(notary_api.NotaryError):
                api.run("submit", [str(self.candidate)], *self.paths("submit-again"), 300)
        self.assertEqual(sum(call[0][2] == "submit" for call in self.transport.calls), 1)

    def test_auth_failure_and_malformed_json_do_not_authorize_an_upload(self):
        def fail(command, options):
            options["stderr"].write(("HTTP status 401. Credential " + self.environment["IOS_ASC_KEY_ID"]).encode())
            return subprocess.CompletedProcess(command, 69)
        self.transport.side_effect = fail
        with self.api() as api:
            with self.assertRaises(notary_api.NotaryError) as caught:
                api.verify_team(*self.paths("team"))
            self.assertEqual(caught.exception.returncode, 69)
            self.assertIn("401", self.paths("team")[1].read_text())
            self.assertNotIn(self.environment["IOS_ASC_KEY_ID"], self.paths("team")[1].read_text())
            with self.assertRaises(notary_api.NotaryError):
                api.run("submit", [str(self.candidate)], *self.paths("submit"), 300)
        def malformed(command, options):
            options["stdout"].write(b'{"broken JSON')
            return subprocess.CompletedProcess(command, 0)
        self.transport.side_effect = malformed
        with self.api() as api, self.assertRaises(notary_api.NotaryError):
            api.verify_team(*self.paths("malformed"))
        self.assertTrue(all(call[0][2] == "info" for call in self.transport.calls))

    def test_operation_arguments_deadlines_and_evidence_paths_are_bounded(self):
        with self.api() as api:
            invalid = [
                ("submit", [str(self.candidate), "--wait"], 300),
                ("history", ["--apple-id", "other-account"], 60),
                ("history", ["--output-format", "plist"], 60),
                ("wait", [SUBMISSION, "--timeout", "1500s"], 60),
                ("wait", [SUBMISSION], 1900),
                ("history", [], float("nan")),
                ("history", [], 0),
                ("store-credentials", [], 60),
                ("log", [SUBMISSION, str(self.proofs / "unsafe-direct-log.json")], 60),
            ]
            for operation, arguments, timeout in invalid:
                with self.subTest(operation=operation, arguments=arguments), self.assertRaises(notary_api.NotaryError):
                    api.run(operation, arguments, *self.paths("invalid"), timeout)
            with self.assertRaises(notary_api.NotaryError):
                api.run("history", [], self.root / "outside.json", self.paths("invalid")[1], 60)
        self.assertEqual(self.transport.calls, [])
        with self.assertRaises(notary_api.NotaryError), self.api(temp_root=self.proofs):
            self.fail("Private credentials were placed in evidence")


if __name__ == "__main__":
    unittest.main()
