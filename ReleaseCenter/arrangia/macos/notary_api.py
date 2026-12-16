#!/usr/bin/env python3
"""ARRANGIA-only App Store Connect notarization transport.

This module never signs, packages, retries or publishes a binary. A caller must
validate the exact signed candidate and persist its submission-attempt marker
before calling ``run('submit', ...)``. One context permits at most one upload.
The reusable API key stays in a 0600 file outside evidence and is removed when
the context exits. Only redacted output is returned or written to evidence.
"""
from __future__ import annotations

import base64
import binascii
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import uuid
from typing import Mapping, Sequence

from package_support import check_notary_history, normalize_apple_team_id, redact_notary_text

# Confirmed in ARRANGIA's accepted 0.4.0 release evidence, artifact 16781889545,
# release-evidence/macOS/sign/notary-log.json. This reference is deliberately
# independent of the current release version/candidate approval manifest.
REFERENCE_SUBMISSION_ID = "94867c05-c3dd-4af9-a663-f67a8b015e2a"
REFERENCE_CANDIDATE = "LIBERTY-arrangia-macOS-Universal-v0.4.0-CANDIDATE-NOT-FOR-DISTRIBUTION.pkg"
REFERENCE_ARCHIVE_SHA256 = "b9e39b0f0c607238cd3bf8c1ba8adc1e04d31287c44939cde162eb8219f93335"

_LIMITS = {"info": 120, "history": 120, "log": 120, "submit": 300, "wait": 1830}
_MAX_CAPTURE_BYTES = 16 * 1024 * 1024
_SECRET_ENV_NAMES = (
    "IOS_ASC_PRIVATE_KEY", "IOS_ASC_KEY_ID", "IOS_ASC_ISSUER_ID", "IOS_TEAM_ID",
    "APPLE_NOTARY_TEAM_ID", "APPLE_NOTARY_APPLE_ID", "APPLE_NOTARY_APP_PASSWORD",
    "APPLE_P12_PASSWORD", "APPLE_DEVELOPER_ID_APPLICATION_P12_BASE64",
    "APPLE_DEVELOPER_ID_INSTALLER_P12_BASE64", "GH_TOKEN", "GITHUB_TOKEN",
)


class NotaryError(RuntimeError):
    """Safe boundary error; no command line or unredacted subprocess exception.

    ``response`` may contain a sanitized submission ID even on a failed upload.
    The caller must retain that ID and stop; it must not upload again.
    """

    def __init__(self, message, *, operation=None, returncode=None, timed_out=False, response=None):
        super().__init__(message)
        self.operation = operation
        self.returncode = returncode
        self.timed_out = timed_out
        self.response = response


def _require(condition, message):
    if not condition:
        raise NotaryError(message)


def _inside(path, parent):
    return path == parent or parent in path.parents


def _submission_id(value):
    _require(isinstance(value, str) and
             re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", value) is not None,
             "A canonical Apple submission UUID is required.")
    return str(uuid.UUID(value))


def _private_file(path):
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.fchmod(descriptor, 0o600)
    return os.fdopen(descriptor, "wb")


class NotaryAPI:
    """Use the already-configured IOS_ASC_* key for this ARRANGIA release.

    ``verify_team`` checks read-only access to the prior accepted ARRANGIA
    submission. ``require_history`` then applies the existing no-duplicate
    policy and authorizes only that candidate basename. ``run`` accepts
    info/history/submit/wait/log, returns a sanitized JSON object and always
    writes sanitized stdout/stderr evidence before reporting tool failure.

    Arguments omit credentials and output flags. ``--output-format json`` is
    added here (an explicit identical pair is also accepted). For ``log``, pass
    only the submission ID; ``output_path`` receives the actual Apple JSON log,
    after private capture and redaction, rather than the tool's status message.
    """

    def __init__(self, *, expected_team_id, proof_directory, environ: Mapping[str, str] | None = None,
                 runner=None, temp_root=None):
        self.proof_directory = Path(proof_directory).resolve()
        self._expected_team = expected_team_id
        self._environment = dict(os.environ if environ is None else environ)
        self._runner = subprocess.run if runner is None else runner
        self._temp_root = temp_root
        self._temporary = None
        self._active = False
        self._used = False
        self._team_verified = False
        self._candidate = None
        self._submit_attempted = False
        self._secrets = []
        self._key_file = None
        self._key_id = None
        self._issuer_id = None

    def __enter__(self):
        _require(not self._used, "A notarization credential context cannot be reused.")
        self._used = True
        try:
            self._read_credentials()
            self.proof_directory.mkdir(parents=True, exist_ok=True)
            root = Path(self._temp_root or self._environment.get("RUNNER_TEMP") or tempfile.gettempdir()).resolve()
            _require(root.is_dir() and not _inside(root, self.proof_directory),
                     "The private credential directory must be outside release evidence.")
            self._temporary = tempfile.TemporaryDirectory(prefix="arrangia-notary-private-", dir=root)
            private = Path(self._temporary.name)
            os.chmod(private, 0o700)
            self._key_file = private / "AuthKey.p8"
            with _private_file(self._key_file) as stream:
                stream.write(self._private_key.encode("utf-8"))
            self._secrets.append(str(private))
            # The child receives only the explicitly supplied credential file
            # and IDs. Certificate/password/API secrets need not be inherited.
            self._child_environment = {key: value for key, value in self._environment.items()
                                       if key not in _SECRET_ENV_NAMES}
            self._active = True
            return self
        except BaseException:
            self._cleanup()
            raise

    def __exit__(self, exception_type, exception, traceback):
        self._cleanup()
        return False

    def _cleanup(self):
        self._active = False
        if self._temporary is not None:
            self._temporary.cleanup()
            self._temporary = None
        self._environment.clear()
        self._private_key = ""
        self._secrets.clear()
        self._key_id = self._issuer_id = None
        self._key_file = None
        if hasattr(self, "_child_environment"):
            self._child_environment.clear()

    def _read_credentials(self):
        required = ("IOS_ASC_PRIVATE_KEY", "IOS_ASC_KEY_ID", "IOS_ASC_ISSUER_ID", "IOS_TEAM_ID", "APPLE_NOTARY_TEAM_ID")
        _require(all(isinstance(self._environment.get(name), str) and self._environment[name].strip()
                     for name in required), "Required App Store Connect notarization configuration is missing.")
        key_id = self._environment["IOS_ASC_KEY_ID"].strip()
        issuer_id = self._environment["IOS_ASC_ISSUER_ID"].strip()
        _require(re.fullmatch(r"[A-Z0-9]{10}", key_id) is not None,
                 "Invalid App Store Connect key identifier format.")
        _require(re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", issuer_id) is not None,
                 "Invalid App Store Connect issuer identifier format.")
        try:
            signing_team = normalize_apple_team_id(self._environment["APPLE_NOTARY_TEAM_ID"])
            api_team = normalize_apple_team_id(self._environment["IOS_TEAM_ID"])
            expected_team = normalize_apple_team_id(self._expected_team)
        except (ValueError, AttributeError, TypeError):
            raise NotaryError("Invalid Apple team identifier format.") from None
        _require(api_team == signing_team == expected_team,
                 "Configured Apple signing and API teams do not match the verified candidate team.")
        private_key = self._environment["IOS_ASC_PRIVATE_KEY"].strip()
        _require(len(private_key) <= 16384, "Invalid App Store Connect private-key envelope.")
        match = re.fullmatch(r"-----BEGIN PRIVATE KEY-----\r?\n([A-Za-z0-9+/=\r\n]+)\r?\n-----END PRIVATE KEY-----", private_key)
        _require(match is not None, "Invalid App Store Connect private-key envelope.")
        try:
            decoded = base64.b64decode(re.sub(r"\s", "", match[1]), validate=True)
        except (binascii.Error, ValueError):
            raise NotaryError("Invalid App Store Connect private-key encoding.") from None
        _require(len(decoded) >= 32 and decoded[0] == 0x30, "Invalid App Store Connect private-key encoding.")
        # PEM/DER framing is checked locally; Apple validates the actual key.
        self._private_key = private_key + "\n"
        self._key_id, self._issuer_id = key_id, issuer_id
        self._secrets = [self._environment[name] for name in _SECRET_ENV_NAMES if self._environment.get(name)]
        self._secrets.extend([private_key, re.sub(r"\s", "", match[1]), key_id, issuer_id,
                              signing_team, api_team, expected_team])
        self._secrets.extend(line for line in private_key.splitlines() if len(line) >= 16)

    def _evidence_path(self, value):
        requested = Path(value)
        _require(not requested.is_symlink(), "Evidence paths must not be symbolic links.")
        path = requested.resolve()
        _require(_inside(path, self.proof_directory) and path != self.proof_directory,
                 "Notarization evidence must stay inside the evidence directory.")
        _require(not path.exists() or path.is_file(), "Notarization evidence must be a regular file.")
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    @staticmethod
    def _write_evidence(path, text):
        descriptor, temporary = tempfile.mkstemp(prefix=".notary-evidence-", dir=path.parent)
        try:
            os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(text)
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def _read_redacted(self, path):
        if not path.exists():
            return ""
        _require(path.stat().st_size <= _MAX_CAPTURE_BYTES,
                 "Notarytool output exceeded the evidence size limit.")
        return redact_notary_text(path.read_text(encoding="utf-8", errors="replace"), self._secrets)

    def _arguments(self, operation, arguments, timeout):
        _require(isinstance(arguments, (list, tuple)) and
                 all(isinstance(value, str) and value and "\0" not in value for value in arguments),
                 "Notarytool arguments must be a list of nonempty text values.")
        values = list(arguments)
        if "--output-format" in values:
            position = values.index("--output-format")
            _require(values[position:position + 2] == ["--output-format", "json"],
                     "Notarytool evidence must use JSON output.")
            del values[position:position + 2]
        if operation == "history":
            _require(not values, "Apple history does not accept additional arguments here.")
        elif operation in {"info", "log"}:
            _require(len(values) == 1, "This read-only Apple operation requires one submission ID.")
            values[0] = _submission_id(values[0])
        elif operation == "wait":
            _require(len(values) in {1, 3}, "Apple wait requires an ID and an optional bounded timeout.")
            values[0] = _submission_id(values[0])
            if len(values) == 1:
                values += ["--timeout", str(max(1, int(timeout) - 5)) + "s"]
            _require(values[1] == "--timeout" and re.fullmatch(r"[1-9][0-9]*s", values[2]) is not None,
                     "Apple wait timeout must use a positive number of seconds.")
            _require(int(values[2][:-1]) <= 1800 and int(values[2][:-1]) <= timeout,
                     "Apple wait timeout exceeds its local bound.")
        elif operation == "submit":
            _require(len(values) == 1, "Submit only the verified candidate; waiting must be a separate operation.")
            candidate = Path(values[0])
            _require(not candidate.is_symlink() and candidate.is_file(), "The signed candidate is not a regular file.")
            candidate = candidate.resolve()
            _require(self._team_verified and self._candidate == candidate.name,
                     "Submission requires the ARRANGIA team proof and an approving Apple history check.")
            _require(not self._submit_attempted, "A submission was already attempted; do not upload again.")
            values[0] = str(candidate)
        return values

    def run(self, operation: str, arguments: Sequence[str], output_path, error_path, timeout):
        """Run one bounded notarytool operation; never retry a failed request."""
        _require(self._active, "Enter the notarization credential context before using it.")
        _require(operation in _LIMITS, "Unsupported notarization operation.")
        _require(isinstance(timeout, (int, float)) and not isinstance(timeout, bool) and math.isfinite(timeout)
                 and 1 <= timeout <= _LIMITS[operation], "Notarization timeout is outside the operation's permitted bounds.")
        values = self._arguments(operation, arguments, timeout)
        output = self._evidence_path(output_path)
        errors = self._evidence_path(error_path)
        _require(output != errors, "Notarization JSON and error evidence must use separate files.")
        if operation == "submit":
            # Set before spawning: an uncertain transport result is still an
            # upload attempt and must never trigger an automatic retry.
            self._submit_attempted = True
        returncode = None
        timed_out = False
        launch_failed = False
        response = None
        with tempfile.TemporaryDirectory(prefix=operation + "-", dir=self._temporary.name) as temporary:
            private = Path(temporary)
            stdout_path, stderr_path = private / "stdout", private / "stderr"
            raw_log = private / "apple-log.json"
            if operation == "log":
                # Match the validated Apple CLI path: notarytool creates this
                # absent destination itself, inside the private 0700 directory.
                values.append(str(raw_log))
            command = ["/usr/bin/xcrun", "notarytool", operation, *values,
                       "--key", str(self._key_file), "--key-id", self._key_id,
                       "--issuer", self._issuer_id, "--output-format", "json"]
            try:
                with _private_file(stdout_path) as stdout, _private_file(stderr_path) as stderr:
                    try:
                        result = self._runner(command, stdout=stdout, stderr=stderr, timeout=timeout,
                                              env=self._child_environment, check=False)
                        returncode = result.returncode
                    except subprocess.TimeoutExpired:
                        timed_out = True
                        returncode = 124
                        stderr.write(b"\nLocal deadline exceeded. Inspect the saved submission ID; do not resubmit.\n")
                    except Exception:
                        launch_failed = True
                        stderr.write(b"\nNotarytool could not complete its local execution. No automatic retry is permitted.\n")
            finally:
                # No raw stdout, stderr or downloaded Apple log leaves this
                # private directory, including timeout/failed-tool paths.
                clean_stdout = self._read_redacted(stdout_path)
                clean_errors = self._read_redacted(stderr_path)
                clean_result = self._read_redacted(raw_log) if operation == "log" else clean_stdout
                if operation == "log" and clean_stdout:
                    clean_errors += "\nNotarytool log response:\n" + clean_stdout
                self._write_evidence(output, clean_result)
                self._write_evidence(errors, clean_errors)
                try:
                    decoded = json.loads(clean_result)
                    response = decoded if isinstance(decoded, dict) else None
                except (ValueError, TypeError):
                    response = None
        if timed_out or launch_failed or returncode != 0:
            message = "Notarytool " + operation + (" exceeded its local deadline." if timed_out else " failed.")
            raise NotaryError(message + " Inspect the sanitized evidence; never retry an upload automatically.",
                              operation=operation, returncode=returncode, timed_out=timed_out, response=response) from None
        if response is None:
            raise NotaryError("Notarytool returned no valid JSON object; inspect sanitized evidence.",
                              operation=operation, returncode=returncode) from None
        return response

    def verify_team(self, output_path, error_path, timeout=60):
        """Require this API key to see the known accepted ARRANGIA submission."""
        self._team_verified = False
        self._candidate = None
        value = self.run("info", [REFERENCE_SUBMISSION_ID], output_path, error_path, timeout)
        _require(value.get("id") == REFERENCE_SUBMISSION_ID and value.get("status") == "Accepted"
                 and value.get("name") == REFERENCE_CANDIDATE,
                 "Apple API access did not prove the expected accepted ARRANGIA submission.")
        self._team_verified = True
        return value

    def require_history(self, candidate_name, output_path, error_path, timeout=120):
        """Apply ARRANGIA's existing history policy before authorizing one upload."""
        self._candidate = None
        _require(self._team_verified, "Verify the ARRANGIA Apple team proof before authorizing a candidate.")
        value = self.run("history", [], output_path, error_path, timeout)
        try:
            result = check_notary_history(value, candidate_name)
        except (ValueError, TypeError):
            raise NotaryError("Apple history does not authorize another upload. Inspect the sanitized history and existing submission IDs.") from None
        self._candidate = candidate_name
        return result
