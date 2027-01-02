#!/usr/bin/env bash
# Isolated signing job: only trusted ReleaseCenter scripts run with secrets.
# No source checkout or project compilation is executed in this job.
set +x
set -euo pipefail
: "${LIBERTY_PRODUCT_NAME:?}"
: "${LIBERTY_SLUG:?}"
: "${LIBERTY_VERSION:?}"
for key in APPLE_DEVELOPER_ID_APPLICATION_P12_BASE64 \
  APPLE_DEVELOPER_ID_INSTALLER_P12_BASE64 APPLE_P12_PASSWORD \
  APPLE_NOTARY_TEAM_ID; do
  if [[ -z "${!key:-}" ]]; then
    echo "::error::Signing secret $key is not present in the ECHO 86 repository."
    exit 1
  fi
done
if [[ "$LIBERTY_SLUG" == spectral-studio ]]; then
  # Normalize this identifier only; never alter passwords or certificate data.
  APPLE_NOTARY_TEAM_ID="$(/usr/bin/python3 - <<'PY'
import os, re, sys
identifier = os.environ['APPLE_NOTARY_TEAM_ID'].strip()
if not re.fullmatch(r'[A-Z0-9]{10}', identifier):
    sys.exit('::error::Invalid Apple notarization team identifier.')
sys.stdout.write(identifier)
PY
)"
  printf '::add-mask::%s\n' "$APPLE_NOTARY_TEAM_ID"
fi
kc="$RUNNER_TEMP/liberty-release-center.keychain-db"
app="$RUNNER_TEMP/liberty-app.p12"
installer="$RUNNER_TEMP/liberty-installer.p12"
notary_temp=""
keychain_created=false
cleanup() {
  rm -f "$app" "$installer"
  if [[ -n "$notary_temp" ]]; then rm -rf "$notary_temp"; fi
  if [[ "$keychain_created" == true ]]; then
    /usr/bin/security delete-keychain "$kc" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
notary_auth="${LIBERTY_NOTARY_AUTH:-apple-id}"
notary_errors=/dev/stderr
declare -a notary_args=()
report_notary_error() {
  local message="$1" log="$2" http_code
  http_code="$(/usr/bin/python3 - "$log" <<'PY'
import pathlib, re, sys
try:
    text = pathlib.Path(sys.argv[1]).read_text(errors='replace')
except OSError:
    text = ''
match = re.search(r'\bHTTP(?:\s+status(?:\s+code)?)?\s*[:=]?\s*([45][0-9]{2})\b', text, re.IGNORECASE)
if match:
    print(match.group(1))
PY
)"
  if [[ -n "$http_code" ]]; then
    echo "::error::$message (HTTP $http_code)"
  else
    echo "::error::$message"
  fi
}
case "$notary_auth" in
  apple-id)
    for key in APPLE_NOTARY_APPLE_ID APPLE_NOTARY_APP_PASSWORD; do
      if [[ -z "${!key:-}" ]]; then
        echo "::error::Required Apple ID notarization configuration is missing: $key"
        exit 1
      fi
    done
    notary_args=(--apple-id "$APPLE_NOTARY_APPLE_ID" \
      --password "$APPLE_NOTARY_APP_PASSWORD" --team-id "$APPLE_NOTARY_TEAM_ID")
    ;;
  app-store-connect)
    [[ "$LIBERTY_SLUG" == spectral-studio || "$LIBERTY_SLUG" == vocal-studio || "$LIBERTY_SLUG" == sfzreborn || "$LIBERTY_SLUG" == omniscience || "$LIBERTY_SLUG" == liberty-daw ]] || {
      echo "::error::App Store Connect notarization is not configured for this product."
      exit 1
    }
    for key in IOS_ASC_PRIVATE_KEY IOS_ASC_KEY_ID IOS_ASC_ISSUER_ID IOS_TEAM_ID; do
      if [[ -z "${!key:-}" ]]; then
        echo "::error::Required shared App Store Connect notarization configuration is missing: $key"
        exit 1
      fi
    done
    normalized_ids="$(/usr/bin/python3 - <<'PY'
import os, re, sys
key_id = os.environ['IOS_ASC_KEY_ID'].strip()
issuer_id = os.environ['IOS_ASC_ISSUER_ID'].strip()
team_id = os.environ['IOS_TEAM_ID'].strip()
if (not re.fullmatch(r'[A-Z0-9]{10}', key_id)
        or not re.fullmatch(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}', issuer_id)
        or not re.fullmatch(r'[A-Z0-9]{10}', team_id)):
    sys.exit('::error::Invalid App Store Connect notarization identifiers.')
if team_id != os.environ['APPLE_NOTARY_TEAM_ID'].strip():
    sys.exit('::error::Configured Apple signing and API teams do not match.')
print(key_id, issuer_id, team_id)
PY
)"
    read -r api_key_id api_issuer_id api_team_id <<< "$normalized_ids"
    unset normalized_ids
    printf '::add-mask::%s\n' "$api_key_id" "$api_issuer_id" "$api_team_id"
    notary_temp="$(umask 077; mktemp -d "$RUNNER_TEMP/liberty-notary.XXXXXX")"
    notary_key="$notary_temp/AuthKey.p8"
    notary_errors="$notary_temp/submit-error.log"
    (
      umask 077
      printf '%s\n' "$IOS_ASC_PRIVATE_KEY" > "$notary_key"
      : > "$notary_errors"
    )
    unset IOS_ASC_PRIVATE_KEY
    if ! /usr/bin/openssl pkey -in "$notary_key" -noout -passin pass: >/dev/null 2>/dev/null; then
      echo "::error::Invalid App Store Connect private key."
      exit 1
    fi
    notary_args=(--key "$notary_key" --key-id "$api_key_id" --issuer "$api_issuer_id")
    if ! (
      umask 077
      /usr/bin/xcrun notarytool history "${notary_args[@]}" --output-format json \
        > "$notary_temp/history.json" 2> "$notary_temp/probe-error.log" || exit 1
      /usr/bin/xcrun notarytool info e52ee2f0-39ed-4827-be60-7a6acdfffa5a \
        "${notary_args[@]}" --output-format json \
        > "$notary_temp/info.json" 2> "$notary_temp/probe-error.log" || exit 1
    ); then
      report_notary_error "App Store Connect notarization authentication or team proof failed." "$notary_temp/probe-error.log"
      exit 1
    fi
    if ! /usr/bin/python3 - "$notary_temp/history.json" "$notary_temp/info.json" <<'PY'
import json, pathlib, sys
try:
    history = json.loads(pathlib.Path(sys.argv[1]).read_text())
    info = json.loads(pathlib.Path(sys.argv[2]).read_text())
    valid = (isinstance(history, dict) and isinstance(info, dict)
             and info.get('id') == 'e52ee2f0-39ed-4827-be60-7a6acdfffa5a'
             and info.get('status') == 'Accepted'
             and isinstance(info.get('name'), str))
except (OSError, ValueError, TypeError):
    valid = False
sys.exit(0 if valid else 1)
PY
    then
      echo "::error::App Store Connect notarization team proof is invalid."
      exit 1
    fi
    echo "App Store Connect notarization authentication and Spectral team proof verified."
    ;;
  *)
    echo "::error::Unsupported notarization authentication mode."
    exit 1
    ;;
esac
pass="$(/usr/bin/uuidgen)"
/usr/bin/security create-keychain -p "$pass" "$kc"
keychain_created=true
/usr/bin/security set-keychain-settings -lut 21600 "$kc"
/usr/bin/security unlock-keychain -p "$pass" "$kc"
/usr/bin/security list-keychains -d user -s "$kc"
/usr/bin/security default-keychain -s "$kc"
printf %s "$APPLE_DEVELOPER_ID_APPLICATION_P12_BASE64" | /usr/bin/base64 -D > "$app"
printf %s "$APPLE_DEVELOPER_ID_INSTALLER_P12_BASE64" | /usr/bin/base64 -D > "$installer"
/usr/bin/security import "$app" -k "$kc" -P "$APPLE_P12_PASSWORD" -T /usr/bin/codesign
/usr/bin/security import "$installer" -k "$kc" -P "$APPLE_P12_PASSWORD" -T /usr/bin/pkgbuild -T /usr/bin/productbuild
/usr/bin/security set-key-partition-list -S apple-tool:,apple: -s -k "$pass" "$kc"
app_identity="$(/usr/bin/security find-identity -v -p codesigning "$kc" | /usr/bin/awk -F '"' '/Developer ID Application/{print $2; exit}')"
installer_identity="$(/usr/bin/security find-identity -v "$kc" | /usr/bin/awk -F '"' '/Developer ID Installer/{print $2; exit}')"
if [[ -z "$app_identity" || -z "$installer_identity" ]]; then
  echo "::error::Developer ID Application / Installer identity unavailable."
  exit 1
fi

input="$GITHUB_WORKSPACE/incoming"
root="$RUNNER_TEMP/liberty-pkg"
mkdir -p "$root/Applications"
declare -a paths=()
specs=()
if [[ "${LIBERTY_STANDALONE:-false}" == true ]]; then
  specs+=("app.zip:app:Applications")
  mkdir -p "$root/Applications"
fi
for spec in "${specs[@]}"; do
  IFS=: read -r zip ext folder <<< "$spec"
  dir="$RUNNER_TEMP/unpack-$ext"
  mkdir -p "$dir"
  /usr/bin/ditto -x -k "$input/$zip" "$dir"
  source="$dir/${LIBERTY_PRODUCT_NAME}.$ext"
  test -d "$source" || { echo "::error::Missing signed source $source"; exit 1; }
  if [[ "$LIBERTY_SLUG" == liberty-daw && "$ext" == app ]]; then
    test "$(lipo -archs "$source/Contents/MacOS/Liberty")" = arm64
    /usr/bin/codesign --verify --deep --strict "$source"
    resource_manifest() {
      /usr/bin/python3 - "$source" "$1" <<'PY'
import hashlib, json, pathlib, sys
root=pathlib.Path(sys.argv[1])
native={bytes.fromhex(x) for x in ('cffaedfe','feedfacf','cefaedfe','feedface','cafebabe','bebafeca','cafebabf','bfbafeca')}
result={}
for p in sorted(root.rglob('*')):
    rel=p.relative_to(root)
    if '_CodeSignature' in rel.parts or p.name=='CodeResources': continue
    if p.is_symlink(): result[str(rel)] = ['link',str(p.readlink())]; continue
    if not p.is_file(): continue
    with p.open('rb') as f:
        if f.read(4) in native: continue
        f.seek(0)
        h=hashlib.sha256()
        for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
    result[str(rel)]=h.hexdigest()
json.dump(result,open(sys.argv[2],'w'),sort_keys=True)
PY
    }
    resource_manifest "$RUNNER_TEMP/DAW-resources-before.json"
    # Sign all native helpers, including the bundled voice/recognition runtimes.
    while IFS= read -r -d '' native; do
      if /usr/bin/file -b "$native" | grep -q '^Mach-O'; then
        /usr/bin/codesign --force --options runtime --timestamp --sign "$app_identity" "$native"
      fi
    done < <(/usr/bin/find "$source" -type f -print0)
    /usr/bin/codesign --force --deep --options runtime --timestamp --sign "$app_identity" "$source"
    resource_manifest "$RUNNER_TEMP/DAW-resources-after.json"
    cmp "$RUNNER_TEMP/DAW-resources-before.json" "$RUNNER_TEMP/DAW-resources-after.json"
  elif [[ "$LIBERTY_SLUG" == spectral-studio && "$ext" == app ]]; then
    /usr/bin/codesign --force --deep --options runtime --timestamp \
      --entitlements "$GITHUB_WORKSPACE/ReleaseCenter/macos/spectral-entitlements.plist" \
      --sign "$app_identity" "$source"
  else
    /usr/bin/codesign --force --deep --options runtime --timestamp \
      --sign "$app_identity" "$source"
  fi
  /usr/bin/codesign --verify --deep --strict --verbose=2 "$source"
  signature="$(/usr/bin/codesign --display --verbose=2 "$source" 2>&1)"
  grep -Fq 'Authority=Developer ID Application:' <<< "$signature" || {
    echo "::error::Invalid Developer ID Application signature on $source"; exit 1;
  }
  if [[ "$ext" == "component" ]]; then
    destination="$root/Library/Audio/Plug-Ins/Components/$(basename "$source")"
  elif [[ "$ext" == app ]]; then
    destination="$root/Applications/$(basename "$source")"
  else
    destination="$root/Library/Audio/Plug-Ins/VST3/$(basename "$source")"
  fi
  /usr/bin/ditto "$source" "$destination"
  /usr/bin/codesign --verify --deep --strict --verbose=2 "$destination"
  paths+=("$destination")
done
if [[ "$LIBERTY_SLUG" == spectral-studio ]]; then
  test -s "$input/SOURCE-PROVENANCE.json"
  /usr/bin/ditto "$input/extras" "$root/Library/Application Support/Liberty Music Software/$LIBERTY_PRODUCT_NAME"
fi
out="$GITHUB_WORKSPACE/release-output"
mkdir -p "$out"
package="$out/LIBERTY-${LIBERTY_SLUG}-macOS-ARM64-v${LIBERTY_VERSION}-SIGNED-NOTARIZED.pkg"
# Keep upgrades at the standard install paths even if an old app was moved.
components="$RUNNER_TEMP/liberty-components.plist"
/usr/bin/pkgbuild --analyze --root "$root" "$components"
/usr/bin/python3 - "$components" <<'PY'
import plistlib, sys
with open(sys.argv[1], 'rb') as stream:
    components = plistlib.load(stream)
for component in components:
    component['BundleIsRelocatable'] = False
    component['BundleOverwriteAction'] = 'upgrade'
with open(sys.argv[1], 'wb') as stream:
    plistlib.dump(components, stream)
PY
pkg_args=(--root "$root" \
  --component-plist "$components" --ownership recommended \
  --identifier "com.libertymusicsoftware.${LIBERTY_SLUG}.installer" \
  --version "$LIBERTY_VERSION" --install-location / \
  --sign "$installer_identity")
if [[ "$LIBERTY_SLUG" == spectral-studio && "$LIBERTY_VERSION" != 0.1.1 ]]; then
  pkg_args+=(--scripts "$GITHUB_WORKSPACE/ReleaseCenter/macos/spectral-installer-scripts")
fi
if [[ "$LIBERTY_SLUG" == sfzreborn && "${LIBERTY_SFZ_CATALOGUE_REPAIR:-false}" == true ]]; then
  pkg_args+=(--scripts "$GITHUB_WORKSPACE/ReleaseCenter/macos/sfz-reborn-installer-scripts")
fi
/usr/bin/pkgbuild "${pkg_args[@]}" "$package"
/usr/sbin/pkgutil --check-signature "$package"
payload="$(/usr/sbin/pkgutil --payload-files "$package")"
if [[ "${LIBERTY_STANDALONE:-false}" == true ]]; then
  grep -Fq "Applications/${LIBERTY_PRODUCT_NAME}.app/Contents/MacOS/" <<< "$payload" || exit 1
fi

response="$RUNNER_TEMP/liberty-notarization.json"
if ! /usr/bin/xcrun notarytool submit "$package" "${notary_args[@]}" \
  --wait --output-format json > "$response" 2> "$notary_errors"; then
  if [[ "$notary_auth" == app-store-connect ]]; then
    report_notary_error "Apple notarization submission failed. No installer is published." "$notary_errors"
  else
    echo "::error::Apple notarization submission failed. No installer is published."
  fi
  exit 1
fi
status="$(/usr/bin/python3 -c 'import json,sys;print(json.load(open(sys.argv[1])).get("status","Unknown"))' "$response")"
echo "Apple notary status: $status"
if [[ "$status" != "Accepted" ]]; then
  echo "::error::Apple did not accept notarization. No installer is published."
  exit 1
fi
/usr/bin/xcrun stapler staple "$package"
/usr/bin/xcrun stapler validate "$package"
/usr/sbin/spctl --assess --type install --verbose=2 "$package"
/usr/sbin/pkgutil --check-signature "$package"
test -s "$package"
if [[ "$LIBERTY_SLUG" == spectral-studio ]]; then
  /usr/bin/python3 - "$input/SOURCE-PROVENANCE.json" "$response" "$package" "$out/RELEASE-PROVENANCE.json" <<'PY'
import hashlib, json, pathlib, sys
source = json.loads(pathlib.Path(sys.argv[1]).read_text())
response = json.loads(pathlib.Path(sys.argv[2]).read_text())
package = pathlib.Path(sys.argv[3])
source['delivery'] = {'filename': package.name, 'sha256': hashlib.sha256(package.read_bytes()).hexdigest(),
                      'apple_status': response['status'], 'notarization_id': response['id'],
                      'stapler_validated': True, 'gatekeeper_validated': True,
                      'installer_signature_validated': True}
pathlib.Path(sys.argv[4]).write_text(json.dumps(source, indent=2) + '\n')
PY
fi
/usr/bin/python3 - "$response" "$out/APPLE-NOTARY-RESULT.json" <<'PY'
import json, sys
data=json.load(open(sys.argv[1]))
assert data.get("status") == "Accepted"
json.dump({"status":data["status"],"id":data["id"]},open(sys.argv[2],"w"),indent=2)
PY
echo "SIGNED, NOTARIZED and STAPLED installer verified: $(basename "$package")"
