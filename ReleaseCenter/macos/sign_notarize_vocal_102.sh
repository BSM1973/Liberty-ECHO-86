#!/usr/bin/env bash
# Isolated signing job: only trusted ReleaseCenter scripts run with secrets.
# No source checkout or project compilation is executed in this job.
set -euo pipefail
: "${LIBERTY_PRODUCT_NAME:?}"
: "${LIBERTY_SLUG:?}"
: "${LIBERTY_VERSION:?}"
for key in APPLE_DEVELOPER_ID_APPLICATION_P12_BASE64 \
  APPLE_DEVELOPER_ID_INSTALLER_P12_BASE64 APPLE_P12_PASSWORD \
  APPLE_NOTARY_API_KEY_P8_BASE64 APPLE_NOTARY_KEY_ID APPLE_NOTARY_ISSUER_ID; do
  if [[ -z "${!key:-}" ]]; then
    echo "::error::Required signing or notarization configuration is missing: $key"
    exit 1
  fi
done
APPLE_NOTARY_KEY_ID="${APPLE_NOTARY_KEY_ID//[[:space:]]/}"
APPLE_NOTARY_ISSUER_ID="${APPLE_NOTARY_ISSUER_ID//[[:space:]]/}"
[[ -n "$APPLE_NOTARY_KEY_ID" && -n "$APPLE_NOTARY_ISSUER_ID" ]] || { echo "::error::Invalid Apple API key configuration"; exit 1; }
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
pass="$(/usr/bin/uuidgen)"
app="$RUNNER_TEMP/liberty-app.p12"
installer="$RUNNER_TEMP/liberty-installer.p12"
notary_key="$RUNNER_TEMP/liberty-notary-vocal.p8"
trap 'rm -f "$app" "$installer" "$notary_key"' EXIT
/usr/bin/security create-keychain -p "$pass" "$kc"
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
mkdir -p "$root/Library/Audio/Plug-Ins/Components" "$root/Library/Audio/Plug-Ins/VST3"
declare -a paths=()
specs=("au.zip:component:Components" "vst3.zip:vst3:VST3")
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
  if [[ "$LIBERTY_SLUG" == spectral-studio && "$ext" == app ]]; then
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
package="$out/LIBERTY-${LIBERTY_SLUG}-macOS-Universal-v${LIBERTY_VERSION}-SIGNED-NOTARIZED.pkg"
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
/usr/bin/pkgbuild "${pkg_args[@]}" "$package"
/usr/sbin/pkgutil --check-signature "$package"
payload="$(/usr/sbin/pkgutil --payload-files "$package")"
grep -Fq "Library/Audio/Plug-Ins/Components/${LIBERTY_PRODUCT_NAME}.component" <<< "$payload" || exit 1
grep -Fq "Library/Audio/Plug-Ins/VST3/${LIBERTY_PRODUCT_NAME}.vst3" <<< "$payload" || exit 1
if [[ "${LIBERTY_STANDALONE:-false}" == true ]]; then
  grep -Fq "Applications/${LIBERTY_PRODUCT_NAME}.app/Contents/MacOS/" <<< "$payload" || exit 1
fi

response="$RUNNER_TEMP/liberty-notarization.json"
umask 077
printf %s "$APPLE_NOTARY_API_KEY_P8_BASE64" | /usr/bin/base64 -D > "$notary_key"
chmod 600 "$notary_key"
/usr/bin/xcrun notarytool submit "$package" \
  --key "$notary_key" \
  --key-id "$APPLE_NOTARY_KEY_ID" \
  --issuer "$APPLE_NOTARY_ISSUER_ID" \
  --wait --output-format json > "$response"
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
echo "SIGNED, NOTARIZED and STAPLED installer verified: $(basename "$package")"
