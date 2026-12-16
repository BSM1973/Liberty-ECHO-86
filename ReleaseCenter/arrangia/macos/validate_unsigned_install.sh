#!/usr/bin/env bash
# Destructive installation testing is restricted to a disposable GitHub runner.
# No Apple signing credentials and no plug-in/application execution are needed.
set -euo pipefail
set +x
fail() { echo "::error::$*" >&2; exit 1; }
installer=""
approved_dir="${GITHUB_WORKSPACE:-$PWD}/approved"
evidence_dir="${GITHUB_WORKSPACE:-$PWD}/release-evidence/macOS"
while [[ $# -gt 0 ]]; do
  [[ $# -ge 2 ]] || fail "Expected --installer-path FILE --approved-dir DIR --evidence-dir DIR"
  case "$1" in
    --installer-path) installer="$2";;
    --approved-dir) approved_dir="$2";;
    --evidence-dir) evidence_dir="$2";;
    *) fail "Unknown argument: $1";;
  esac
  shift 2
done
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_OS:-}" == macOS && "$(uname -s)" == Darwin ]] ||
  fail "Installation validation is allowed only on an ephemeral GitHub Actions macOS runner."
for key in APPLE_DEVELOPER_ID_APPLICATION_P12_BASE64 APPLE_DEVELOPER_ID_INSTALLER_P12_BASE64 \
  APPLE_P12_PASSWORD APPLE_NOTARY_APPLE_ID APPLE_NOTARY_APP_PASSWORD APPLE_NOTARY_TEAM_ID; do
  [[ -z "${!key:-}" ]] || fail "Installation validation must not receive Apple secrets: $key is present."
done
[[ -f "$installer" && "$(basename "$installer")" == LIBERTY-arrangia-macOS-Universal-v0.5.0-UNSIGNED.pkg ]] ||
  fail "Expected ARRANGIA's explicitly unsigned qualification package."
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
approved_dir="$(cd "$approved_dir" && pwd -P)"
mkdir -p "$evidence_dir/install"
evidence_dir="$(cd "$evidence_dir/install" && pwd -P)"
destinations=(/Library/Audio/Plug-Ins/Components/ARRANGIA.component /Library/Audio/Plug-Ins/VST3/ARRANGIA.vst3
  /Applications/ARRANGIA.app '/Library/Application Support/Liberty Music Software/ARRANGIA')
receipts=(au vst3 standalone documentation)
for destination in "${destinations[@]}"; do
  [[ ! -e "$destination" ]] || fail "The runner contains an existing installation: $destination"
done
for kind in "${receipts[@]}"; do
  if /usr/sbin/pkgutil --pkg-info "com.libertymusicsoftware.arrangia.$kind" >/dev/null 2>&1; then
    fail "The runner contains an existing ARRANGIA receipt: $kind"
  fi
done
install_started=false
cleanup() {
  local result=$?
  trap - EXIT INT TERM
  set +e
  if [[ "$install_started" == true ]]; then
    # The preflight above proves these exact paths/receipts were absent.
    for destination in "${destinations[@]}"; do sudo rm -rf "$destination"; done
    for kind in "${receipts[@]}"; do sudo /usr/sbin/pkgutil --forget "com.libertymusicsoftware.arrangia.$kind" >/dev/null 2>&1; done
  fi
  printf '{"exit_code":%d,"apple_credentials_present":false,"plugin_execution":false}\n' "$result" > "$evidence_dir/process-result.json"
  exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
/usr/bin/python3 "$script_dir/package_support.py" verify-input "$approved_dir" > "$evidence_dir/approved-before-install.json"
/usr/sbin/installer -showChoicesXML -pkg "$installer" -target / > "$evidence_dir/installer-choices.plist"
install_started=true
sudo /usr/sbin/installer -pkg "$installer" -target / -verboseR > "$evidence_dir/installer.log" 2>&1
for kind in "${receipts[@]}"; do
  /usr/sbin/pkgutil --pkg-info-plist "com.libertymusicsoftware.arrangia.$kind" > "$evidence_dir/$kind-receipt.plist"
  /usr/bin/python3 - "$evidence_dir/$kind-receipt.plist" "$kind" <<'PY'
import plistlib, sys
with open(sys.argv[1], 'rb') as stream:
    receipt = plistlib.load(stream)
assert receipt['pkg-version'] == '0.5.0', 'Installed version mismatch'
assert receipt['pkgid'] == 'com.libertymusicsoftware.arrangia.' + sys.argv[2], 'Installed receipt mismatch'
PY
done
/usr/bin/python3 "$script_dir/package_support.py" verify-installed "$approved_dir" > "$evidence_dir/installed-files.json"
/usr/bin/python3 "$script_dir/package_support.py" verify-input "$approved_dir" > "$evidence_dir/approved-after-install.json"
echo "Real Installer test passed: AU, VST3, application, notices and four receipts match the qualified payload."
