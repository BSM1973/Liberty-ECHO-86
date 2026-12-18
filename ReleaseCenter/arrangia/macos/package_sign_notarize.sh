#!/usr/bin/env bash
# ARRANGIA's qualified binaries are copied, packaged, and optionally signed.
# No compiler, plug-in host, AU validation, or application is executed here.
set -euo pipefail
set +x
umask 077

usage() {
  echo "Usage: $0 --mode unsigned|sign [--approved-dir DIR] [--output-dir DIR] [--evidence-dir DIR]"
}
fail() { echo "::error::$*" >&2; exit 1; }
mode=""
approved_dir="${GITHUB_WORKSPACE:-$PWD}/approved"
output_dir="${GITHUB_WORKSPACE:-$PWD}/release-output"
evidence_dir="${GITHUB_WORKSPACE:-$PWD}/release-evidence/macOS"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --mode|--approved-dir|--output-dir|--evidence-dir)
      [[ $# -ge 2 ]] || { usage; exit 2; }
      case "$1" in
        --mode) mode="$2";;
        --approved-dir) approved_dir="$2";;
        --output-dir) output_dir="$2";;
        --evidence-dir) evidence_dir="$2";;
      esac
      shift 2;;
    --help|-h) usage; exit 0;;
    *) usage; exit 2;;
  esac
done
[[ "$mode" == unsigned || "$mode" == sign ]] || { usage; exit 2; }
[[ "$(uname -s)" == Darwin ]] || fail "This packager requires macOS and Apple's packaging tools."
version="${LIBERTY_VERSION:-0.5.0}"
[[ "$version" == 0.5.0 ]] || fail "This importer/packager is pinned to qualified ARRANGIA 0.5.0."
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
approved_dir="$(cd "$approved_dir" && pwd -P)"
output_dir="$(/usr/bin/python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve())' "$output_dir")"
evidence_dir="$(/usr/bin/python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve())' "$evidence_dir/$mode")"
case "$output_dir/" in "$approved_dir/"*) fail "Output cannot modify approved input.";; esac
case "$evidence_dir/" in "$approved_dir/"*) fail "Evidence cannot modify approved input.";; esac
mkdir -p "$output_dir" "$evidence_dir"
stem="LIBERTY-arrangia-macOS-Universal-v$version"
secret_names=(APPLE_DEVELOPER_ID_APPLICATION_P12_BASE64 APPLE_DEVELOPER_ID_INSTALLER_P12_BASE64
  APPLE_P12_PASSWORD APPLE_NOTARY_APPLE_ID APPLE_NOTARY_APP_PASSWORD APPLE_NOTARY_TEAM_ID)
for key in "${secret_names[@]}"; do
  if [[ "$mode" == sign ]]; then
    [[ -n "${!key:-}" ]] || fail "Required signing secret is missing: $key"
  else
    [[ -z "${!key:-}" ]] || fail "Unsigned packaging must run without Apple secrets: $key is present."
  fi
done
if [[ "$mode" == sign ]]; then
  # Secret editors may retain an outer newline. Normalize only this identifier;
  # passwords and certificate data are used exactly as supplied.
  normalized_team_id="$(/usr/bin/python3 - "$script_dir" <<'PY'
import os, sys
sys.path.insert(0, sys.argv[1])
from package_support import normalize_apple_team_id
try:
    print(normalize_apple_team_id(os.environ['APPLE_NOTARY_TEAM_ID']))
except ValueError as error:
    print(str(error), file=sys.stderr)
    sys.exit(1)
PY
)" || fail "Apple team identifier format is invalid. No signing was attempted."
  if [[ "${GITHUB_ACTIONS:-}" == true ]]; then
    printf '::add-mask::%s\n' "$normalized_team_id"
  fi
  export APPLE_NOTARY_TEAM_ID="$normalized_team_id"
  unset normalized_team_id
  [[ ! -e "$evidence_dir/notary-submission-attempt.json" ]] ||
    fail "A submission was already attempted here. Inspect its ID/status; never resubmit automatically."
  [[ ! -e "$output_dir/$stem-SIGNED-NOTARIZED.pkg" ]] || fail "The qualified output already exists."
fi

work_dir="$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/arrangia-package.XXXXXX")"
keychain=""
cleanup() {
  local result=$?
  trap - EXIT INT TERM
  set +e
  if [[ -f "$work_dir/original-keychains.json" ]]; then
    /usr/bin/python3 - "$work_dir/original-keychains.json" <<'PY'
import json, subprocess, sys
with open(sys.argv[1]) as stream:
    original = json.load(stream)
subprocess.run(['/usr/bin/security', 'list-keychains', '-d', 'user', '-s', *original], check=True)
PY
    if [[ $? -ne 0 ]]; then
      echo "::error::Could not restore the original user keychain search list." >&2
      [[ "$result" -ne 0 ]] || result=1
    fi
  fi
  if [[ -n "$keychain" ]]; then
    /usr/bin/security delete-keychain "$keychain" >/dev/null 2>&1
  fi
  rm -rf "$work_dir"
  printf '{"mode":"%s","exit_code":%d}\n' "$mode" "$result" > "$evidence_dir/process-result.json"
  exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

/usr/bin/python3 "$script_dir/package_support.py" verify-input "$approved_dir" > "$evidence_dir/input-check.json"
cp "$approved_dir/source-manifest.json" "$evidence_dir/source-manifest.json"
mkdir -p "$work_dir/roots" "$work_dir/packages" "$work_dir/resources"
cp "$script_dir/ReadMe.txt" "$work_dir/resources/ReadMe.txt"
sed "s/@VERSION@/$version/g" "$script_dir/Distribution.xml.in" > "$work_dir/Distribution.xml"
cp "$work_dir/Distribution.xml" "$evidence_dir/Distribution.xml"

# codesign also needs the imported private key in its user search context.
# Preserve the original list before keychain creation, then restore it on exit.
# The runner's default keychain is not changed; --keychain remains explicit.
if [[ "$mode" == sign ]]; then
  /usr/bin/python3 - "$work_dir/original-keychains.json" <<'PY'
import json, pathlib, shlex, subprocess, sys
original = shlex.split(subprocess.check_output(['/usr/bin/security', 'list-keychains', '-d', 'user'], text=True))
pathlib.Path(sys.argv[1]).write_text(json.dumps(original))
PY
  keychain="$work_dir/arrangia-signing.keychain-db"
  keychain_password="$(/usr/bin/uuidgen)"
  /usr/bin/security create-keychain -p "$keychain_password" "$keychain"
  /usr/bin/security set-keychain-settings -lut 3600 "$keychain"
  /usr/bin/security unlock-keychain -p "$keychain_password" "$keychain"
  /usr/bin/python3 - "$work_dir/original-keychains.json" "$keychain" <<'PY'
import json, subprocess, sys
with open(sys.argv[1]) as stream:
    original = json.load(stream)
subprocess.run(['/usr/bin/security', 'list-keychains', '-d', 'user', '-s', sys.argv[2], *original], check=True)
PY
  printf %s "$APPLE_DEVELOPER_ID_APPLICATION_P12_BASE64" | /usr/bin/base64 -D > "$work_dir/application.p12"
  printf %s "$APPLE_DEVELOPER_ID_INSTALLER_P12_BASE64" | /usr/bin/base64 -D > "$work_dir/installer.p12"
  /usr/bin/security import "$work_dir/application.p12" -k "$keychain" -P "$APPLE_P12_PASSWORD" -T /usr/bin/codesign >/dev/null
  /usr/bin/security import "$work_dir/installer.p12" -k "$keychain" -P "$APPLE_P12_PASSWORD" -T /usr/bin/productbuild >/dev/null
  /usr/bin/security set-key-partition-list -S apple-tool:,apple: -s -k "$keychain_password" "$keychain" >/dev/null
  rm -f "$work_dir/application.p12" "$work_dir/installer.p12"
  app_identity="$(/usr/bin/security find-identity -v -p codesigning "$keychain" | /usr/bin/awk -F '"' '/Developer ID Application/{print $2; exit}')"
  installer_identity="$(/usr/bin/security find-identity -v "$keychain" | /usr/bin/awk -F '"' '/Developer ID Installer/{print $2; exit}')"
  [[ -n "$app_identity" ]] || fail "Developer ID Application identity is unavailable in the temporary keychain."
  [[ -n "$installer_identity" ]] || fail "Developer ID Installer identity is unavailable in the temporary keychain."
  [[ "$app_identity" == *"($APPLE_NOTARY_TEAM_ID)" ]] ||
    fail "Developer ID Application identity belongs to a different Apple team."
  [[ "$installer_identity" == *"($APPLE_NOTARY_TEAM_ID)" ]] ||
    fail "Developer ID Installer identity belongs to a different Apple team."
  echo "Developer ID Application and Installer identities verified for the configured team."
fi

for spec in 'au:component:Library/Audio/Plug-Ins/Components' 'vst3:vst3:Library/Audio/Plug-Ins/VST3' 'standalone:app:Applications'; do
  IFS=: read -r kind extension destination <<< "$spec"
  root="$work_dir/roots/$kind"
  relative="$destination/ARRANGIA.$extension"
  mkdir -p "$root/$destination"
  /usr/bin/ditto "$approved_dir/ARRANGIA.$extension" "$root/$relative"
  # mktemp and secrets remain private; package directories must be readable by
  # every account after installation, including the intermediate Library path.
  /usr/bin/find "$root" -type d -exec chmod 755 {} +
  if [[ "$mode" == sign ]]; then
    # In-process AU/VST3 plugins inherit their DAW's entitlements. Only the
    # standalone executable grants permission to load another developer's code.
    signing_options=(--force --deep --options runtime --timestamp
      --keychain "$keychain" --sign "$app_identity")
    if [[ "$kind" == standalone ]]; then
      scanner="$root/$relative/Contents/MacOS/ArrangiaPluginScanner"
      if [[ -f "$scanner" ]]; then
        /usr/bin/codesign --force --options runtime --timestamp --keychain "$keychain" --sign "$app_identity" --entitlements "$script_dir/Standalone.entitlements.plist" "$scanner"
        /usr/bin/codesign --verify --strict "$scanner"
      fi
      signing_options+=(--entitlements "$script_dir/Standalone.entitlements.plist")
    fi
    /usr/bin/codesign "${signing_options[@]}" "$root/$relative"
    /usr/bin/codesign --verify --deep --strict --verbose=2 "$root/$relative" > "$evidence_dir/$kind-verify.log" 2>&1
    /usr/bin/codesign --display --verbose=4 "$root/$relative" > "$evidence_dir/$kind-signature.log" 2>&1
    grep -Fq 'Authority=Developer ID Application:' "$evidence_dir/$kind-signature.log" || fail "Missing Developer ID authority: $kind"
    grep -Fxq "TeamIdentifier=$APPLE_NOTARY_TEAM_ID" "$evidence_dir/$kind-signature.log" || fail "Wrong signing team: $kind"
    grep -Eq 'flags=.*runtime' "$evidence_dir/$kind-signature.log" || fail "Hardened runtime not enabled: $kind"
    grep -q '^Timestamp=' "$evidence_dir/$kind-signature.log" || fail "No secure timestamp: $kind"
    /usr/bin/python3 "$script_dir/package_support.py" verify-entitlements "$root/$relative" "$kind" \
      > "$evidence_dir/$kind-entitlements.json"
  fi
  component_plist="$evidence_dir/$kind-components.plist"
  /usr/bin/pkgbuild --analyze --root "$root" "$component_plist"
  /usr/bin/python3 "$script_dir/package_support.py" set-relocation "$component_plist" "$relative" > "$evidence_dir/$kind-relocation.json"
  /usr/bin/pkgbuild --root "$root" --component-plist "$component_plist" \
    --identifier "com.libertymusicsoftware.arrangia.$kind" --version "$version" --install-location / \
    --ownership recommended "$work_dir/packages/arrangia-$kind.pkg"
done
documentation="Library/Application Support/Liberty Music Software/ARRANGIA"
mkdir -p "$work_dir/roots/documentation/$documentation"
for name in INSTALLATION.md JUCE-LICENSE.md Inter-FONT-LICENSE.txt source-manifest.json; do
  cp "$approved_dir/$name" "$work_dir/roots/documentation/$documentation/$name"
  chmod 644 "$work_dir/roots/documentation/$documentation/$name"
done
/usr/bin/find "$work_dir/roots/documentation" -type d -exec chmod 755 {} +
/usr/bin/pkgbuild --root "$work_dir/roots/documentation" \
  --identifier com.libertymusicsoftware.arrangia.documentation --version "$version" \
  --install-location / --ownership recommended "$work_dir/packages/arrangia-documentation.pkg"

if [[ "$mode" == unsigned ]]; then
  package="$output_dir/$stem-UNSIGNED.pkg"
  [[ ! -e "$package" ]] || fail "Unsigned output already exists."
  /usr/bin/productbuild --distribution "$work_dir/Distribution.xml" --resources "$work_dir/resources" \
    --package-path "$work_dir/packages" "$package"
else
  package="$evidence_dir/$stem-CANDIDATE-NOT-FOR-DISTRIBUTION.pkg"
  [[ ! -e "$package" ]] || fail "A signing candidate already exists."
  /usr/bin/productbuild --distribution "$work_dir/Distribution.xml" --resources "$work_dir/resources" \
    --package-path "$work_dir/packages" --sign "$installer_identity" --keychain "$keychain" "$package"
  /usr/sbin/pkgutil --check-signature "$package" > "$evidence_dir/installer-signature-before-notary.log" 2>&1
  grep -Fq 'Developer ID Installer:' "$evidence_dir/installer-signature-before-notary.log" || fail "Installer certificate missing."
  grep -Fq "($APPLE_NOTARY_TEAM_ID)" "$evidence_dir/installer-signature-before-notary.log" || fail "Installer belongs to another team."
fi

# Inspect the actual product archive, including each payload and distinct receipt.
/usr/sbin/pkgutil --expand-full "$package" "$work_dir/expanded"
/usr/bin/python3 "$script_dir/package_support.py" inspect "$work_dir/expanded" "$work_dir/roots" > "$evidence_dir/package-structure.json"
if [[ "$mode" == sign ]]; then
  /usr/bin/python3 "$script_dir/package_support.py" verify-package-entitlements "$work_dir/expanded" \
    > "$evidence_dir/package-entitlements-before-notary.json"
fi
/usr/bin/python3 "$script_dir/package_support.py" verify-input "$approved_dir" > "$evidence_dir/approved-unchanged.json"
(cd "$(dirname "$package")" && /usr/bin/shasum -a 256 "$(basename "$package")") > "$package.sha256"
if [[ "$mode" == unsigned ]]; then
  cp "$package.sha256" "$evidence_dir/unsigned-package.sha256"
  echo "Unsigned installer structure and frozen payload verified: $(basename "$package")"
  [[ -z "${GITHUB_OUTPUT:-}" ]] || printf 'unsigned_pkg=%s\n' "$package" >> "$GITHUB_OUTPUT"
  exit 0
fi

# This wrapper bounds even a stalled upload and never retries a submission.
# Only sanitized responses leave the private temporary credential directory.
run_notary() {
  /usr/bin/python3 - "$script_dir" "$work_dir" "$@" <<'PY'
import os, pathlib, subprocess, sys, tempfile
script_dir, work_dir, operation, output, errors, seconds, *arguments = sys.argv[1:]
sys.path.insert(0, script_dir)
from package_support import redact_notary_text
secrets = [os.environ.get(name, '') for name in
           ('APPLE_NOTARY_APPLE_ID', 'APPLE_NOTARY_APP_PASSWORD', 'APPLE_P12_PASSWORD')]
with tempfile.TemporaryDirectory(prefix='notary-private-', dir=work_dir) as temporary:
    stdout_path, stderr_path = (pathlib.Path(temporary) / name for name in ('stdout', 'stderr'))
    captures = [(stdout_path, pathlib.Path(output)), (stderr_path, pathlib.Path(errors))]
    if operation == 'log':
        raw_log = pathlib.Path(temporary) / 'notary-log.json'
        captures.append((raw_log, pathlib.Path(arguments[1])))
        arguments[1] = str(raw_log)
    command = ['/usr/bin/xcrun', 'notarytool', operation, *arguments,
               '--apple-id', os.environ['APPLE_NOTARY_APPLE_ID'],
               '--password', os.environ['APPLE_NOTARY_APP_PASSWORD'],
               '--team-id', os.environ['APPLE_NOTARY_TEAM_ID']]
    try:
        with stdout_path.open('w') as stdout, stderr_path.open('w') as stderr:
            try:
                result = subprocess.run(command, stdout=stdout, stderr=stderr, timeout=int(seconds))
                sys.exit(result.returncode)
            except subprocess.TimeoutExpired:
                stderr.write('\nLocal deadline exceeded. Inspect the saved submission ID; do not resubmit.\n')
                sys.exit(124)
    finally:
        for raw, destination in captures:
            if raw.exists():
                destination.write_text(redact_notary_text(raw.read_text(errors='replace'), secrets))
PY
}
wait_seconds="${ARRANGIA_NOTARY_WAIT_SECONDS:-1500}"
[[ "$wait_seconds" =~ ^[0-9]+$ && "$wait_seconds" -ge 60 && "$wait_seconds" -le 1800 ]] ||
  fail "ARRANGIA_NOTARY_WAIT_SECONDS must be between 60 and 1800."

# Apple history survives a cancelled runner. Concurrency serializes jobs; this
# guard also prevents fresh jobs from duplicating an unfinished/accepted upload.
run_notary history "$evidence_dir/notary-history.json" "$evidence_dir/notary-history.stderr.log" 120 \
  --output-format json || fail "Apple history could not be retrieved. No submission will be attempted."
/usr/bin/python3 "$script_dir/package_support.py" notary-history "$evidence_dir/notary-history.json" \
  "$(basename "$package")" > "$evidence_dir/notary-history-check.json" ||
  fail "Apple history does not authorize a new submission. Inspect its saved record and existing ID."
/usr/bin/python3 - "$package" "$evidence_dir/notary-submission-attempt.json" <<'PY'
from datetime import datetime, timezone
import hashlib, json, pathlib, sys
package = pathlib.Path(sys.argv[1])
pathlib.Path(sys.argv[2]).write_text(json.dumps({
    'started_at': datetime.now(timezone.utc).isoformat(), 'candidate': package.name,
    'candidate_sha256': hashlib.sha256(package.read_bytes()).hexdigest(),
    'submit_attempts': 1, 'automatic_resubmission': False}, indent=2) + '\n')
PY
submit_result=0
run_notary submit "$evidence_dir/notary-submit.json" "$evidence_dir/notary-submit.stderr.log" 300 \
  "$package" --output-format json || submit_result=$?
submission_id="$(/usr/bin/python3 - "$evidence_dir/notary-submit.json" "$evidence_dir/notary-submission-id.txt" <<'PY'
import json, pathlib, sys, uuid
try:
    value = str(uuid.UUID(json.loads(pathlib.Path(sys.argv[1]).read_text()).get('id', '')))
except (ValueError, TypeError):
    sys.exit(1)
pathlib.Path(sys.argv[2]).write_text(value + '\n')
print(value)
PY
)" || fail "No submission ID returned (exit $submit_result). Inspect saved response; do not resubmit automatically."
echo "Apple submission recorded: $submission_id"
[[ "$submit_result" -eq 0 ]] || fail "Apple upload returned exit $submit_result; the saved submission ID must be inspected."

wait_result=0
run_notary wait "$evidence_dir/notary-wait.json" "$evidence_dir/notary-wait.stderr.log" "$((wait_seconds + 30))" \
  "$submission_id" --timeout "${wait_seconds}s" --output-format json || wait_result=$?
# A read-only log request is useful on rejection too; it cannot resubmit a binary.
run_notary log "$evidence_dir/notary-log-response.json" "$evidence_dir/notary-log.stderr.log" 60 \
  "$submission_id" "$evidence_dir/notary-log.json" --output-format json || true
[[ "$wait_result" -eq 0 ]] || fail "Apple wait did not complete successfully (exit $wait_result). Existing submission: $submission_id."
status="$(/usr/bin/python3 - "$evidence_dir/notary-wait.json" <<'PY'
import json, sys
print(json.load(open(sys.argv[1])).get('status', 'Unknown'))
PY
)"
[[ "$status" == Accepted ]] || fail "Apple status is $status. No qualified installer will be produced."

# Keep the exact pre-submission candidate as evidence. Staple a copy, then gate
# the qualified output name on Apple's acceptance, ticket, and Gatekeeper.
stapled="$work_dir/ARRANGIA-notarized.pkg"
cp "$package" "$stapled"
/usr/bin/xcrun stapler staple "$stapled" > "$evidence_dir/staple.log" 2>&1
/usr/bin/xcrun stapler validate "$stapled" > "$evidence_dir/staple-validate.log" 2>&1
/usr/sbin/spctl --assess --type install --verbose=2 "$stapled" > "$evidence_dir/gatekeeper.log" 2>&1
/usr/sbin/pkgutil --check-signature "$stapled" > "$evidence_dir/installer-signature-final.log" 2>&1
grep -Fq 'Developer ID Installer:' "$evidence_dir/installer-signature-final.log" || fail "Final installer authority missing."
grep -Fq "($APPLE_NOTARY_TEAM_ID)" "$evidence_dir/installer-signature-final.log" || fail "Final installer team mismatch."
/usr/sbin/pkgutil --expand-full "$stapled" "$work_dir/stapled-expanded"
/usr/bin/python3 "$script_dir/package_support.py" verify-package-entitlements "$work_dir/stapled-expanded" \
  > "$evidence_dir/package-entitlements-final.json"
final="$output_dir/$stem-SIGNED-NOTARIZED.pkg"
mv "$stapled" "$final"
(cd "$output_dir" && /usr/bin/shasum -a 256 "$(basename "$final")") > "$final.sha256"
cp "$final.sha256" "$evidence_dir/qualified-package.sha256"
cp "$approved_dir/source-manifest.json" "$output_dir/ARRANGIA-macOS-source-manifest.json"
printf '{"status":"Accepted","submission_id":"%s","stapled":true,"gatekeeper":true,"runtime_entitlements_verified":true,"installer":"%s"}\n' \
  "$submission_id" "$(basename "$final")" > "$evidence_dir/release-result.json"
[[ -z "${GITHUB_OUTPUT:-}" ]] || printf 'signed_pkg=%s\nsubmission_id=%s\n' "$final" "$submission_id" >> "$GITHUB_OUTPUT"
echo "Signed, Apple Accepted, stapled and Gatekeeper-verified: $(basename "$final")"
