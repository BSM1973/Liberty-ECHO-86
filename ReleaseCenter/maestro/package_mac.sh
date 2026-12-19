#!/usr/bin/env bash
set -euo pipefail
set +x
umask 077
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
approved="$(cd approved && pwd)"
out="$PWD/release-output"; evidence="$PWD/release-evidence"; mkdir -p "$out" "$evidence"
work="$(mktemp -d "${RUNNER_TEMP:-/tmp}/maestro-sign.XXXXXX")"; keychain="$work/maestro.keychain-db"
cleanup(){ set +e; if [[ -f "$work/keychains.json" ]]; then /usr/bin/python3 - "$work/keychains.json" <<'PY'
import json,sys,subprocess
subprocess.run(['/usr/bin/security','list-keychains','-d','user','-s',*json.load(open(sys.argv[1]))],check=True)
PY
fi; /usr/bin/security delete-keychain "$keychain" >/dev/null 2>&1; rm -rf "$work"; }
trap cleanup EXIT
for key in APPLE_DEVELOPER_ID_APPLICATION_P12_BASE64 APPLE_DEVELOPER_ID_INSTALLER_P12_BASE64 APPLE_P12_PASSWORD APPLE_NOTARY_TEAM_ID IOS_ASC_PRIVATE_KEY IOS_ASC_KEY_ID IOS_ASC_ISSUER_ID IOS_TEAM_ID; do
 [[ -n "${!key:-}" ]] || { echo "::error::Missing required signing configuration $key"; exit 1; }
done
team="$(printf %s "$APPLE_NOTARY_TEAM_ID" | tr -d '[:space:]')"
[[ "$team" =~ ^[A-Z0-9]{10}$ ]] || exit 1
export APPLE_NOTARY_TEAM_ID="$team"
echo "::add-mask::$team"
/usr/bin/python3 - "$work/keychains.json" <<'PY'
import json,shlex,subprocess,sys
json.dump(shlex.split(subprocess.check_output(['/usr/bin/security','list-keychains','-d','user'],text=True)),open(sys.argv[1],'w'))
PY
password="$(/usr/bin/uuidgen)"
/usr/bin/security create-keychain -p "$password" "$keychain"
/usr/bin/security set-keychain-settings -lut 3600 "$keychain"
/usr/bin/security unlock-keychain -p "$password" "$keychain"
/usr/bin/python3 - "$work/keychains.json" "$keychain" <<'PY'
import json,subprocess,sys
subprocess.run(['/usr/bin/security','list-keychains','-d','user','-s',sys.argv[2],*json.load(open(sys.argv[1]))],check=True)
PY
printf %s "$APPLE_DEVELOPER_ID_APPLICATION_P12_BASE64" | /usr/bin/base64 -D > "$work/app.p12"
printf %s "$APPLE_DEVELOPER_ID_INSTALLER_P12_BASE64" | /usr/bin/base64 -D > "$work/installer.p12"
/usr/bin/security import "$work/app.p12" -k "$keychain" -P "$APPLE_P12_PASSWORD" -T /usr/bin/codesign >/dev/null
/usr/bin/security import "$work/installer.p12" -k "$keychain" -P "$APPLE_P12_PASSWORD" -T /usr/bin/productbuild >/dev/null
/usr/bin/security set-key-partition-list -S apple-tool:,apple: -s -k "$password" "$keychain" >/dev/null
rm -f "$work/"*.p12
app_identity="$(/usr/bin/security find-identity -v -p codesigning "$keychain" | awk -F '"' '/Developer ID Application/{print $2; exit}')"
installer_identity="$(/usr/bin/security find-identity -v "$keychain" | awk -F '"' '/Developer ID Installer/{print $2; exit}')"
[[ "$app_identity" == *"($team)" && "$installer_identity" == *"($team)" ]] || { echo "::error::Developer ID identity mismatch"; exit 1; }
root="$work/payload"; mkdir -p "$root"
for spec in 'AU:component:Library/Audio/Plug-Ins/Components' 'VST3:vst3:Library/Audio/Plug-Ins/VST3' 'Standalone:app:Applications'; do
 IFS=: read -r kind ext dest <<< "$spec"
 name="LIBERTY MAESTRO.$ext"; path="$root/$dest/$name"
 mkdir -p "$root/$dest"
 /usr/bin/ditto "$approved/$kind/$name" "$path"
 /usr/bin/find "$path" -type d -exec chmod 755 {} +
 chmod 755 "$path/Contents/MacOS/LIBERTY MAESTRO" "$path/Contents/MacOS/MaestroScanner"
 [[ "$(/usr/bin/lipo -archs "$path/Contents/MacOS/LIBERTY MAESTRO")" == arm64 ]]
 [[ "$(/usr/bin/lipo -archs "$path/Contents/MacOS/MaestroScanner")" == arm64 ]]
 /usr/bin/codesign --force --options runtime --timestamp --keychain "$keychain" --sign "$app_identity" --entitlements "$script_dir/Standalone.entitlements.plist" "$path/Contents/MacOS/MaestroScanner"
 args=(--force --options runtime --timestamp --keychain "$keychain" --sign "$app_identity")
 if [[ "$kind" == Standalone ]]; then args+=(--entitlements "$script_dir/Standalone.entitlements.plist"); fi
 /usr/bin/codesign "${args[@]}" "$path"
 /usr/bin/codesign --verify --deep --strict --verbose=2 "$path" > "$evidence/$kind-verify.log" 2>&1
 /usr/bin/codesign --display --verbose=4 "$path" > "$evidence/$kind-signature.log" 2>&1
 grep -Fq 'Authority=Developer ID Application:' "$evidence/$kind-signature.log"
 grep -Fxq "TeamIdentifier=$team" "$evidence/$kind-signature.log"
 grep -Eq 'flags=.*runtime' "$evidence/$kind-signature.log"
done
find "$root" -type d -exec chmod 755 {} +
/usr/bin/pkgbuild --analyze --root "$root" "$work/components.plist"
/usr/bin/python3 - "$work/components.plist" <<'PY'
import plistlib,sys
with open(sys.argv[1],"rb") as f: data=plistlib.load(f)
for item in data: item["BundleIsRelocatable"]=False
with open(sys.argv[1],"wb") as f: plistlib.dump(data,f)
PY
/usr/bin/pkgbuild --root "$root" --component-plist "$work/components.plist" --identifier com.libertymusicsoftware.maestro.install --version 1.0.0 --install-location / --ownership recommended "$work/component.pkg"
candidate="$work/LIBERTY-MAESTRO-macOS-ARM64-v1.0.0-CANDIDATE-NOT-FOR-DISTRIBUTION.pkg"
/usr/bin/productbuild --package "$work/component.pkg" --sign "$installer_identity" --keychain "$keychain" "$candidate"
/usr/sbin/pkgutil --check-signature "$candidate" > "$evidence/pkg-signature-before.log" 2>&1
grep -Fq 'Developer ID Installer:' "$evidence/pkg-signature-before.log"
# Existing approved Apple API, exact package, one submission only.
python3 "$script_dir/notarize.py" "$candidate" "$evidence"
/usr/bin/xcrun stapler staple "$candidate" > "$evidence/staple.log" 2>&1
/usr/bin/xcrun stapler validate "$candidate" > "$evidence/staple-validate.log" 2>&1
/usr/sbin/spctl --assess --type install --verbose=2 "$candidate" > "$evidence/gatekeeper.log" 2>&1
/usr/sbin/pkgutil --check-signature "$candidate" > "$evidence/pkg-signature-final.log" 2>&1
# Install in the disposable runner, then compare the actual installed executable and scanner bytes.
sudo /usr/sbin/installer -pkg "$candidate" -target / > "$evidence/install.log" 2>&1
for dest in 'Library/Audio/Plug-Ins/Components/LIBERTY MAESTRO.component' 'Library/Audio/Plug-Ins/VST3/LIBERTY MAESTRO.vst3' 'Applications/LIBERTY MAESTRO.app'; do
 /usr/bin/cmp "$root/$dest/Contents/MacOS/LIBERTY MAESTRO" "/$dest/Contents/MacOS/LIBERTY MAESTRO"
 /usr/bin/cmp "$root/$dest/Contents/MacOS/MaestroScanner" "/$dest/Contents/MacOS/MaestroScanner"
 /usr/bin/codesign --verify --deep --strict "/$dest"
done
final="LIBERTY-MAESTRO-macOS-ARM64-v1.0.0-SIGNED-NOTARIZED.pkg"
cp "$candidate" "$out/$final"
(cd "$out" && shasum -a 256 "$final" > "$final.sha256")
cp "$approved/source-manifest.json" "$out/source-manifest.json"
echo "Apple Accepted, stapled, Gatekeeper and installed binaries verified."
