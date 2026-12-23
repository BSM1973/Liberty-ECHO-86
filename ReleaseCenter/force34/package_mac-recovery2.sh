#!/usr/bin/env bash
set -euo pipefail
set +x
umask 077
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
approved="$(cd approved && pwd)"
out="$PWD/release-output"; evidence="$PWD/release-evidence"; mkdir -p "$out" "$evidence"
work="$(mktemp -d "${RUNNER_TEMP:-/tmp}/ev-sign.XXXXXX")"; keychain="$work/boom.keychain-db"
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
 name="Force Multi Compressor TRIAL.$ext"; path="$root/$dest/$name"
 mkdir -p "$root/$dest"
 /usr/bin/ditto "$approved/$kind/$name" "$path"
 /usr/bin/find "$path" -type d -exec chmod 755 {} +
 chmod 755 "$path/Contents/MacOS/Force Multi Compressor TRIAL"
 [[ "$(/usr/bin/lipo -archs "$path/Contents/MacOS/Force Multi Compressor TRIAL")" == arm64 ]]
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
 relative="$dest/Force Multi Compressor TRIAL.$ext"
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
 /usr/bin/pkgbuild --root "$croot" --component-plist "$work/$kind.plist" --identifier "com.libertymusicsoftware.forcemulticompressor.trial.$kind" --version 0.2.7 --install-location / --filter '^$' --ownership recommended "$work/components/ev-$kind.pkg"
done
candidate="$work/LIBERTY-FORCE-MULTI-COMPRESSOR-TRIAL-v0.34-RECOVERY2-Mac-ARM64-CANDIDATE-NOT-FOR-DISTRIBUTION.pkg"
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
 relative="$dest/Force Multi Compressor TRIAL.$ext"
 verify_payload "$root/$relative" "$work/expanded/ev-$kind.pkg/Payload/$relative" >> "$evidence/expanded-payload.log" 2>&1
done
# Only delete the three exact test bundles on a disposable GitHub-hosted runner.
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]]
destinations=('Library/Audio/Plug-Ins/Components/Force Multi Compressor TRIAL.component' 'Library/Audio/Plug-Ins/VST3/Force Multi Compressor TRIAL.vst3' 'Applications/Force Multi Compressor TRIAL.app')
for dest in "${destinations[@]}"; do sudo /bin/rm -rf "/$dest"; done
verify_installed() {
 for dest in "${destinations[@]}"; do verify_payload "$root/$dest" "/$dest"; done
}
sudo /usr/sbin/installer -pkg "$candidate" -target / > "$evidence/install-clean.log" 2>&1
verify_installed > "$evidence/installed-clean.log" 2>&1
# Prove upgrades remove stale resources without relocating another format.
for dest in "${destinations[@]}"; do sudo /usr/bin/touch "/$dest/Contents/ev-stale-test"; done
sudo /usr/sbin/installer -pkg "$candidate" -target / > "$evidence/install-upgrade.log" 2>&1
verify_installed > "$evidence/installed-upgrade.log" 2>&1
# Verify hardened runtime microphone permission and AU registration.
 /usr/bin/codesign -d --entitlements :- "/Applications/Force Multi Compressor TRIAL.app" > "$evidence/Standalone-entitlements.plist" 2>"$evidence/Standalone-entitlements.log"
 /usr/bin/python3 - "$evidence/Standalone-entitlements.plist" <<'PYENT'
import plistlib,sys
assert plistlib.load(open(sys.argv[1],'rb'))=={'com.apple.security.device.audio-input':True}
PYENT
 /usr/libexec/PlistBuddy -c 'Print :NSMicrophoneUsageDescription' "/Applications/Force Multi Compressor TRIAL.app/Contents/Info.plist"
 type=$(/usr/libexec/PlistBuddy -c 'Print :AudioComponents:0:type' "/Library/Audio/Plug-Ins/Components/Force Multi Compressor TRIAL.component/Contents/Info.plist")
 [[ "$type" == aufx ]]
 [[ "$(/usr/libexec/PlistBuddy -c 'Print :AudioComponents:0:subtype' "/Library/Audio/Plug-Ins/Components/Force Multi Compressor TRIAL.component/Contents/Info.plist")" == FcTr ]]
 [[ "$(/usr/libexec/PlistBuddy -c 'Print :AudioComponents:0:manufacturer' "/Library/Audio/Plug-Ins/Components/Force Multi Compressor TRIAL.component/Contents/Info.plist")" == Lbms ]]
# New, materially corrected installer, one Apple upload; prior digest explicitly forbidden.
mkdir -p "$PWD/notarized-recovery"
cp "$candidate" "$PWD/notarized-recovery/"
python3 "$script_dir/notarize-recovery2.py" "$candidate" "$evidence"
/usr/bin/xcrun stapler staple "$candidate" > "$evidence/staple.log" 2>&1
/usr/bin/xcrun stapler validate "$candidate" > "$evidence/staple-validate.log" 2>&1
/usr/sbin/spctl --assess --type install --verbose=2 "$candidate" > "$evidence/gatekeeper.log" 2>&1
/usr/sbin/pkgutil --check-signature "$candidate" > "$evidence/pkg-signature-final.log" 2>&1
# Preserve the exact notarized package before final checks, but NOT as a delivery artifact.
mkdir -p "$PWD/notarized-recovery"
cp "$candidate" "$PWD/notarized-recovery/"
sudo /usr/sbin/installer -pkg "$candidate" -target / > "$evidence/install-final.log" 2>&1
verify_installed > "$evidence/installed-final.log" 2>&1
# Validate the actual notarized delivery, not a pre-notarization installation.
# The unsigned source AU already passed the same native test in the green run.
# Retry registration and validation in a bounded window, never silently accept failure.
 rm -f "$HOME/Library/Caches/AudioUnitCache/com.apple.audiounits.cache" "$HOME/Library/Caches/AudioUnitCache/com.apple.audiounits.sandboxed.cache"
 /usr/bin/killall -u "$(id -un)" AudioComponentRegistrar 2>/dev/null || true
 validated=0
 for attempt in {1..24}; do
   /usr/bin/auval -a > "$evidence/au-components-$attempt.log" 2>&1 || true
   if /usr/bin/auval -v "$type" FcTr Lbms > "$evidence/auval.log" 2>&1 && grep -Fq 'AU VALIDATION SUCCEEDED' "$evidence/auval.log"; then
     validated=1; break
   fi
   sleep 5
 done
 if [[ "$validated" != 1 ]]; then
   userdir="$HOME/Library/Audio/Plug-Ins/Components"
   mkdir -p "$userdir"
   test ! -e "$userdir/Force Multi Compressor TRIAL.component"
   ditto "/Library/Audio/Plug-Ins/Components/Force Multi Compressor TRIAL.component" "$userdir/Force Multi Compressor TRIAL.component"
   verify_payload "/Library/Audio/Plug-Ins/Components/Force Multi Compressor TRIAL.component" "$userdir/Force Multi Compressor TRIAL.component"
   killall -u "$(id -un)" AudioComponentRegistrar 2>/dev/null || true
   rm -f "$HOME/Library/Caches/AudioUnitCache/com.apple.audiounits.cache" "$HOME/Library/Caches/AudioUnitCache/com.apple.audiounits.sandboxed.cache"
   launchctl kickstart -k "gui/$(id -u)/com.apple.audio.AudioComponentRegistrar" 2>/dev/null || true
   for attempt in {1..12}; do
     if /usr/bin/auval -v "$type" FcTr Lbms > "$evidence/auval.log" 2>&1 && grep -Fq 'AU VALIDATION SUCCEEDED' "$evidence/auval.log"; then validated=1; break; fi
     sleep 5
   done
 fi
 if [[ "$validated" != 1 ]]; then
   cat "$evidence/au-components-24.log"
   if [[ -f "$evidence/auval.log" ]]; then cat "$evidence/auval.log"; fi
   exit 1
 fi

final="LIBERTY-FORCE-MULTI-COMPRESSOR-TRIAL-14-jours-Mac-ARM64-SIGNED-NOTARIZED.pkg"
cp "$candidate" "$out/$final"
(cd "$out" && shasum -a 256 "$final" > "$final.sha256")
cp "$approved/source-manifest.json" "$out/source-manifest.json"
echo "Apple Accepted, stapled, Gatekeeper and every installed bundle resource verified."


