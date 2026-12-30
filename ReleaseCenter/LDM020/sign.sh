#!/bin/bash
# LIBERTY RELEASE CENTER — dedicated Mac import. No source build and no execution
# of the candidate. A separate verified receipt must authorize this input.
set +x
set -euo pipefail
umask 077
cd "$(dirname "$0")"
[[ $# == 2 && "$(uname -s)" == Darwin && "$(uname -m)" == arm64 ]] || exit 1
[[ "${GITHUB_REPOSITORY:-}" == BSM1973/Liberty-ECHO-86 && "${GITHUB_REPOSITORY_ID:-}" == 1456985229 ]]
[[ "${GITHUB_REF:-}" == refs/heads/release-center/ldm-mac-020 && "${GITHUB_RUN_ATTEMPT:-}" == 1 ]]
[[ "${RUNNER_ENVIRONMENT:-}" == github-hosted && "${GITHUB_EVENT_NAME:-}" == push ]]
pkg=$1
approval=$2
[[ "$pkg" == "$RUNNER_TEMP/ldm-input/Liberty-Download-Manager-0.2.0-Mac-ARM64.pkg" ]]
[[ "$approval" == "$RUNNER_TEMP/ldm-input/approved.json" ]]
dest="$RUNNER_TEMP/ldm-delivery"
[[ ! -e "$dest" ]]
work="$(mktemp -d "$RUNNER_TEMP/ldm-sign.XXXXXXXX")"
keychain="$work/signing.keychain-db"
function cleanup {
  /usr/bin/security delete-keychain "$keychain" >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
# The workflow validates the run and its receipt artifact before allowing this step.
# Recheck the application and both executables before opening any certificate.
umask 022
env -i HOME="$HOME" PATH=/usr/bin:/bin:/usr/sbin:/sbin /usr/bin/python3 -B - "$pkg" "$work" "$approval" "${LDM_RUN:?}" "${LDM_COMMIT:?}" "${LDM_ASSET:?}" <<'PY'
from candidate import Path, SHA, expand, check
import sys, json, re
pkg, work, receipt, run, commit, asset = sys.argv[1:]
check(run.isdigit() and asset.isdigit() and re.fullmatch('[a-f0-9]{40}',commit), "Missing qualification")
data=json.loads(Path(receipt).read_text())
check(data == dict(version="0.2.0", scope="mac-arm64", sha256=SHA, run=int(run), commit=commit,
                  asset=int(asset), approved=True), "Invalid receipt")
app=expand(Path(pkg),Path(work)/'expanded')
app.rename(Path(work)/app.name)
PY
umask 077
app="$work/Liberty Download Manager.app"
engine="$app/Contents/MacOS/LibertyEngine"
for name in APPLE_DEVELOPER_ID_APPLICATION_P12_BASE64 APPLE_DEVELOPER_ID_INSTALLER_P12_BASE64 APPLE_P12_PASSWORD APPLE_NOTARY_TEAM_ID IOS_ASC_PRIVATE_KEY IOS_ASC_KEY_ID IOS_ASC_ISSUER_ID IOS_TEAM_ID; do
  [[ -n "${!name:-}" ]] || { echo "::error::Missing signing configuration $name"; exit 1; }
done
team="$(printf %s "$APPLE_NOTARY_TEAM_ID" | tr -d '[:space:]')"
[[ "$team" =~ ^[A-Z0-9]{10}$ && "$team" == "$(printf %s "$IOS_TEAM_ID" | tr -d '[:space:]')" ]]
kid="$(printf %s "$IOS_ASC_KEY_ID" | tr -d '[:space:]')"
issuer="$(printf %s "$IOS_ASC_ISSUER_ID" | tr -d '[:space:]')"
[[ "$kid" =~ ^[A-Z0-9]{10}$ && "$issuer" =~ ^[0-9a-fA-F-]{36}$ ]]
printf %s "$APPLE_DEVELOPER_ID_APPLICATION_P12_BASE64" | /usr/bin/base64 -D > "$work/app.p12"
printf %s "$APPLE_DEVELOPER_ID_INSTALLER_P12_BASE64" | /usr/bin/base64 -D > "$work/installer.p12"
printf '%s\n' "$IOS_ASC_PRIVATE_KEY" > "$work/key.p8"
unset APPLE_DEVELOPER_ID_APPLICATION_P12_BASE64 APPLE_DEVELOPER_ID_INSTALLER_P12_BASE64 IOS_ASC_PRIVATE_KEY
/usr/bin/openssl pkey -in "$work/key.p8" -noout -passin pass: >/dev/null 2>&1
pw="$(/usr/bin/openssl rand -hex 32)"
/usr/bin/security create-keychain -p "$pw" "$keychain"
/usr/bin/security set-keychain-settings -lut 7200 "$keychain"
/usr/bin/security unlock-keychain -p "$pw" "$keychain"
/usr/bin/security list-keychains -d user -s "$keychain"
/usr/bin/security import "$work/app.p12" -k "$keychain" -P "$APPLE_P12_PASSWORD" -T /usr/bin/codesign >/dev/null
/usr/bin/security import "$work/installer.p12" -k "$keychain" -P "$APPLE_P12_PASSWORD" -T /usr/bin/productbuild -T /usr/bin/pkgbuild >/dev/null
unset APPLE_P12_PASSWORD
rm "$work/app.p12" "$work/installer.p12"
/usr/bin/security set-key-partition-list -S apple-tool:,apple: -s -k "$pw" "$keychain" >/dev/null
unset pw
app_id="$(/usr/bin/security find-identity -v -p codesigning "$keychain" | awk -F '"' '/Developer ID Application:/{print $2}')"
pkg_id="$(/usr/bin/security find-identity -v "$keychain" | awk -F '"' '/Developer ID Installer:/{print $2}')"
[[ "$app_id" == "Developer ID Application: "*"($team)" && "$pkg_id" == "Developer ID Installer: "*"($team)" ]]
[[ "$app_id" != *$'\n'* && "$pkg_id" != *$'\n'* ]]
umask 022
for target in "$engine" "$app"; do
  /usr/bin/codesign --force --timestamp --options runtime --sign "$app_id" --keychain "$keychain" "$target"
  /usr/bin/codesign --verify --strict "$target"
  /usr/bin/codesign -dv --verbose=4 "$target" 2>&1 | grep -Fx "TeamIdentifier=$team" >/dev/null
done
/usr/bin/codesign --verify --deep --strict --verbose=2 "$app"
file=Liberty-Download-Manager-0.2.0-Mac-ARM64-Signed.pkg
signed="$work/$file"
/usr/bin/productbuild --component "$app" /Applications --timestamp --sign "$pkg_id" --keychain "$keychain" "$signed"
/usr/sbin/pkgutil --check-signature "$signed" | grep -F "$pkg_id" >/dev/null
umask 077
auth=(--key "$work/key.p8" --key-id "$kid" --issuer "$issuer")
# Submit exactly once. Record the ID separately before waiting.
pending="$RUNNER_TEMP/ldm-pending"
mkdir -m 700 "$pending"
cp -p "$signed" "$pending/$file"
(cd "$pending" && /usr/bin/shasum -a 256 "$file" > SHA256SUMS.txt)
result="$pending/ldm-submission.json"
/usr/bin/xcrun notarytool submit "$signed" "${auth[@]}" --output-format json > "$result"
submission=$(/usr/bin/plutil -extract id raw -o - "$result")
[[ "$submission" =~ ^[0-9a-fA-F-]{36}$ ]]
echo "Notary submission ID $submission"
/usr/bin/xcrun notarytool wait "$submission" "${auth[@]}" --timeout 40m --output-format json > "$work/response.json"
/usr/bin/python3 -I - "$submission" "$work/response.json" <<'PY'
import json,sys
data=json.load(open(sys.argv[2]))
if data.get('status')!='Accepted' or str(data.get('id','')).lower()!=sys.argv[1].lower():
    raise SystemExit("Apple acceptance not confirmed")
PY
/usr/bin/xcrun stapler staple "$signed"
/usr/bin/xcrun stapler validate "$signed"
/usr/sbin/pkgutil --check-signature "$signed" | grep -F "$pkg_id" >/dev/null
/usr/sbin/spctl --assess --type install --verbose=2 "$signed"
umask 022
/usr/sbin/pkgutil --expand-full "$signed" "$work/check"
ditto_app="$(find "$work/check" -type d -name 'Liberty Download Manager.app' -print)"
[[ -d "$ditto_app" && "$ditto_app" == "$work/check/"* ]]
/usr/bin/codesign --verify --deep --strict --verbose=2 "$ditto_app"
for name in LibertyDownloadManager LibertyEngine; do
  cmp "$app/Contents/MacOS/$name" "$ditto_app/Contents/MacOS/$name"
done
/usr/bin/python3 -I - "$ditto_app" <<'PY'
from pathlib import Path
import sys
app=Path(sys.argv[1])
for path in [app,*app.rglob("*")]:
    mask = 0o005 if path.is_dir() or path.parent.name=="MacOS" else 0o004
    if path.is_symlink() or path.stat().st_mode & mask != mask:
        raise SystemExit("Package permission check failed")
PY
umask 077
mkdir "$dest"
mv "$signed" "$dest/$file"
(cd "$dest" && /usr/bin/shasum -a 256 "$file" > SHA256SUMS.txt)
printf '{"id":"%s","status":"Accepted","stapled":true,"gatekeeper":true}\n' "$submission" > "$dest/accepted.json"
rm -f "$pending/$file" "$pending/SHA256SUMS.txt" "$result"
rmdir "$pending"
