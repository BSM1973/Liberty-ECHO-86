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
umask 022
root="$work/payload"; mkdir -p "$root"
for spec in 'AU:component:Library/Audio/Plug-Ins/Components' 'VST3:vst3:Library/Audio/Plug-Ins/VST3' 'Standalone:app:Applications'; do
 IFS=: read -r kind ext dest <<< "$spec"
 name="LIBERTY MAESTRO TRIAL.$ext"; path="$root/$dest/$name"
 mkdir -p "$root/$dest"
 /usr/bin/ditto "$approved/$kind/$name" "$path"
 /usr/bin/find "$path" -type d -exec chmod 755 {} +
 chmod 755 "$path/Contents/MacOS/LIBERTY MAESTRO TRIAL" "$path/Contents/MacOS/MaestroScanner"
 [[ "$(/usr/bin/lipo -archs "$path/Contents/MacOS/LIBERTY MAESTRO TRIAL")" == arm64 ]]
 [[ "$(/usr/bin/lipo -archs "$path/Contents/MacOS/MaestroScanner")" == arm64 ]]
 /usr/bin/codesign --force --options runtime --timestamp --keychain "$keychain" --sign "$app_identity" --entitlements "$script_dir/Standalone.entitlements.plist" "$path/Contents/MacOS/MaestroScanner"
 native_host="$path/Contents/Helpers/MaestroLoadHost.app"
 [[ -f "$native_host/Contents/MacOS/MaestroLoadHost" ]]
 chmod 755 "$native_host/Contents/MacOS/MaestroLoadHost"
 [[ "$(/usr/bin/lipo -archs "$native_host/Contents/MacOS/MaestroLoadHost")" == arm64 ]]
 /usr/bin/codesign --force --options runtime --timestamp --keychain "$keychain" --sign "$app_identity" --entitlements "$script_dir/Standalone.entitlements.plist" "$native_host"
 args=(--force --options runtime --timestamp --keychain "$keychain" --sign "$app_identity")
 if [[ "$kind" == Standalone ]]; then args+=(--entitlements "$script_dir/Standalone.entitlements.plist"); fi
 /usr/bin/codesign "${args[@]}" "$path"
 chmod -R a+rX "$path"
 /usr/bin/codesign --verify --deep --strict --verbose=2 "$path" > "$evidence/$kind-verify.log" 2>&1
 /usr/bin/codesign --display --verbose=4 "$path" > "$evidence/$kind-signature.log" 2>&1
 grep -Fq 'Authority=Developer ID Application:' "$evidence/$kind-signature.log"
 grep -Fxq "TeamIdentifier=$team" "$evidence/$kind-signature.log"
 grep -Eq 'flags=.*runtime' "$evidence/$kind-signature.log"
done
# Package each format separately, forbid relocation and stale-file overlays.
find "$root" -type d -exec chmod 755 {} +
mkdir -p "$work/components" "$work/roots"
for spec in 'AU:component:Library/Audio/Plug-Ins/Components' 'VST3:vst3:Library/Audio/Plug-Ins/VST3' 'Standalone:app:Applications'; do
 IFS=: read -r kind ext dest <<< "$spec"
 relative="$dest/LIBERTY MAESTRO TRIAL.$ext"
 croot="$work/roots/$kind"; mkdir -p "$croot/$dest"
 /usr/bin/ditto "$root/$relative" "$croot/$relative"
 /usr/bin/pkgbuild --analyze --root "$croot" "$work/$kind.plist"
 /usr/bin/python3 - "$work/$kind.plist" "$relative" <<'PYPLIST'
import plistlib,sys
with open(sys.argv[1],"rb") as f: data=plistlib.load(f)
assert len(data)==1 and data[0]["RootRelativeBundlePath"]==sys.argv[2],data
data[0].update(BundleIsRelocatable=False,BundleIsVersionChecked=False,BundleOverwriteAction="upgrade")
with open(sys.argv[1],"wb") as f: plistlib.dump(data,f)
PYPLIST
 /usr/bin/pkgbuild --root "$croot" --component-plist "$work/$kind.plist" --identifier "com.libertymusicsoftware.maestro.trial.$kind" --version 1.0.5.1 --install-location / --filter '^$' --ownership recommended "$work/components/maestro-$kind.pkg"
done
candidate="$work/LIBERTY-MAESTRO-TRIAL-v0.21-Mac-ARM64-CANDIDATE-NOT-FOR-DISTRIBUTION.pkg"
/usr/bin/productbuild --distribution "$script_dir/Distribution.xml" --package-path "$work/components" --sign "$installer_identity" --keychain "$keychain" "$candidate"
/usr/sbin/pkgutil --check-signature "$candidate" > "$evidence/pkg-signature-before.log" 2>&1
grep -Fq 'Developer ID Installer:' "$evidence/pkg-signature-before.log"
# Verify every signed resource, not simply the executable, before asking Apple.
verify_payload() {
 local source="$1" target="$2"
 /usr/bin/python3 "$script_dir/verify_bundle.py" "$source" "$target"
 /usr/bin/codesign --verify --deep --strict --verbose=2 "$target"
}
/usr/sbin/pkgutil --expand-full "$candidate" "$work/expanded"
for spec in 'AU:component:Library/Audio/Plug-Ins/Components' 'VST3:vst3:Library/Audio/Plug-Ins/VST3' 'Standalone:app:Applications'; do
 IFS=: read -r kind ext dest <<< "$spec"
 relative="$dest/LIBERTY MAESTRO TRIAL.$ext"
 verify_payload "$root/$relative" "$work/expanded/maestro-$kind.pkg/Payload/$relative" >> "$evidence/expanded-payload.log" 2>&1
done
# Only delete the three exact test bundles on a disposable GitHub-hosted runner.
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]]
destinations=('Library/Audio/Plug-Ins/Components/LIBERTY MAESTRO TRIAL.component' 'Library/Audio/Plug-Ins/VST3/LIBERTY MAESTRO TRIAL.vst3' 'Applications/LIBERTY MAESTRO TRIAL.app')
for dest in "${destinations[@]}"; do sudo /bin/rm -rf "/$dest"; done
verify_installed() {
 for dest in "${destinations[@]}"; do verify_payload "$root/$dest" "/$dest"; done
}
sudo /usr/sbin/installer -pkg "$candidate" -target / > "$evidence/install-clean.log" 2>&1
verify_installed > "$evidence/installed-clean.log" 2>&1
# Prove upgrades remove stale resources without relocating another format.
for dest in "${destinations[@]}"; do sudo /usr/bin/touch "/$dest/Contents/maestro-stale-test"; done
sudo /usr/sbin/installer -pkg "$candidate" -target / > "$evidence/install-upgrade.log" 2>&1
verify_installed > "$evidence/installed-upgrade.log" 2>&1
# Verify scoped hardened runtime exceptions on the installed executables.
for entry in 'Standalone|/Applications/LIBERTY MAESTRO TRIAL.app' 'Scanner|/Applications/LIBERTY MAESTRO TRIAL.app/Contents/MacOS/MaestroScanner' 'LoadHost|/Applications/LIBERTY MAESTRO TRIAL.app/Contents/Helpers/MaestroLoadHost.app' 'AU-LoadHost|/Library/Audio/Plug-Ins/Components/LIBERTY MAESTRO TRIAL.component/Contents/Helpers/MaestroLoadHost.app' 'VST3-LoadHost|/Library/Audio/Plug-Ins/VST3/LIBERTY MAESTRO TRIAL.vst3/Contents/Helpers/MaestroLoadHost.app'; do
 IFS='|' read -r label executable <<< "$entry"
 /usr/bin/codesign -d --entitlements :- "$executable" > "$evidence/$label-entitlements.plist" 2>"$evidence/$label-entitlements.log"
 /usr/bin/python3 - "$evidence/$label-entitlements.plist" <<'PYENT'
import plistlib,sys
d=plistlib.load(open(sys.argv[1],'rb'))
assert d=={'com.apple.security.cs.disable-library-validation':True,'com.apple.security.cs.allow-unsigned-executable-memory':True},d
PYENT
done
# Exercise the exact signed and installed scanner before any Apple submission.
helper="/Applications/LIBERTY MAESTRO TRIAL.app/Contents/MacOS/MaestroScanner"
"$helper" list AudioUnit "$evidence/au-registry.xml"
"$helper" validate AudioUnit 'AudioUnit:Synths/aumu,samp,appl' "$evidence/au-sampler-load.xml"
/usr/bin/python3 - "$evidence" <<'PYAU'
import sys,pathlib,xml.etree.ElementTree as ET
p=pathlib.Path(sys.argv[1])
registry=ET.parse(p/'au-registry.xml').getroot()
identifier='AudioUnit:Synths/aumu,samp,appl'
c=next((x for x in registry if x.get('id')==identifier),None)
assert c is not None and c.find('PLUGIN') is not None,'Signed helper AU registry metadata missing'
d=c.find('PLUGIN')
assert d.get('format')=='AudioUnit' and d.get('isInstrument')=='1',ET.tostring(d)
loaded=ET.parse(p/'au-sampler-load.xml').getroot()
assert len(loaded)==1 and loaded[0].get('format')=='AudioUnit',ET.tostring(loaded)
print('Installed signed scanner: registry and actual AUSampler load verified')
request=ET.Element('LoadCheck',rate='48000',block='512')
request.append(d)
ET.ElementTree(request).write(p/'au-load-request.xml',encoding='utf-8')

PYAU
# Verify the signed installed helper's new lifecycle preflight, not just discovery.
native_host="/Applications/LIBERTY MAESTRO TRIAL.app/Contents/Helpers/MaestroLoadHost.app/Contents/MacOS/MaestroLoadHost"
"$native_host" loadcheck AudioUnit "$evidence/au-load-request.xml" "$evidence/au-loadcheck.xml"
/usr/bin/python3 - "$evidence/au-loadcheck.xml" <<'PYLOAD'
import sys,xml.etree.ElementTree as ET
x=ET.parse(sys.argv[1]).getroot()
assert x.get('host')=='native-gui' and x.get('ok')=='1' and x.get('stage')=='complete',ET.tostring(x)
print('Signed installed AU lifecycle preflight passed')
PYLOAD
# New, materially corrected installer, one Apple upload; prior digest explicitly forbidden.
python3 "$script_dir/notarize.py" "$candidate" "$evidence"
/usr/bin/xcrun stapler staple "$candidate" > "$evidence/staple.log" 2>&1
/usr/bin/xcrun stapler validate "$candidate" > "$evidence/staple-validate.log" 2>&1
/usr/sbin/spctl --assess --type install --verbose=2 "$candidate" > "$evidence/gatekeeper.log" 2>&1
/usr/sbin/pkgutil --check-signature "$candidate" > "$evidence/pkg-signature-final.log" 2>&1
# Preserve the exact notarized package before final checks, but NOT as a delivery artifact.
mkdir -p "$PWD/notarized-recovery"
cp "$candidate" "$PWD/notarized-recovery/"
sudo /usr/sbin/installer -pkg "$candidate" -target / > "$evidence/install-final.log" 2>&1
verify_installed > "$evidence/installed-final.log" 2>&1
final="LIBERTY-MAESTRO-TRIAL-14-jours-Mac-ARM64-SIGNED-NOTARIZED.pkg"
cp "$candidate" "$out/$final"
(cd "$out" && shasum -a 256 "$final" > "$final.sha256")
cp "$approved/source-manifest.json" "$out/source-manifest.json"
echo "Apple Accepted, stapled, Gatekeeper and every installed bundle resource verified."


