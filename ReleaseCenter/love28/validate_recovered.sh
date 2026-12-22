#!/usr/bin/env bash
set -euo pipefail
test "$RUNNER_ARCH" = ARM64
test "$RUNNER_ENVIRONMENT" = github-hosted
mac="release-output/LIBERTY-LOVE-EQ-TRIAL-14-jours-Mac-ARM64-SIGNED-NOTARIZED.pkg"
win="release-output/LIBERTY-LOVE-EQ-TRIAL-14-jours-Windows-x64-UNSIGNED.exe"
echo "926d1fc1109fd6f6a0dd3ac00555ff88a6da03ded17db92faa682a43f2e9dfa5  $mac" | shasum -a 256 -c -
echo "30491dfdfd507fbeb6802d201a33dde8a6d12b3ab2f26fcda694d76bbe5c1b0f  $win" | shasum -a 256 -c -
pkgutil --check-signature "$mac"
xcrun stapler validate "$mac"
spctl --assess --type install --verbose=2 "$mac"
expanded="$RUNNER_TEMP/love28-recovery-expanded"
pkgutil --expand-full "$mac" "$expanded"
sudo installer -pkg "$mac" -target /
for spec in 'AU:component:Library/Audio/Plug-Ins/Components' 'VST3:vst3:Library/Audio/Plug-Ins/VST3' 'Standalone:app:Applications'; do
 IFS=: read -r kind ext dir <<< "$spec"
 name="LOVE EQ TRIAL.$ext"
 python3 ReleaseCenter/love28/verify_bundle.py "$expanded/love-$kind.pkg/Payload/$dir/$name" "/$dir/$name"
 codesign --verify --deep --strict --verbose=2 "/$dir/$name"
 test "$(lipo -archs "/$dir/$name/Contents/MacOS/LOVE EQ TRIAL")" = arm64
done
au="/Library/Audio/Plug-Ins/Components/LOVE EQ TRIAL.component"
plist="$au/Contents/Info.plist"
type=$(/usr/libexec/PlistBuddy -c 'Print :AudioComponents:0:type' "$plist")
subtype=$(/usr/libexec/PlistBuddy -c 'Print :AudioComponents:0:subtype' "$plist")
manufacturer=$(/usr/libexec/PlistBuddy -c 'Print :AudioComponents:0:manufacturer' "$plist")
test "$type" = aufx
test "$subtype" = LeTr
test "$manufacturer" = LbMs
echo "Verified installed identifiers: $type $subtype $manufacturer"
refresh() {
 /usr/bin/killall -u "$(id -un)" AudioComponentRegistrar 2>/dev/null || true
 rm -f "$HOME/Library/Caches/AudioUnitCache/com.apple.audiounits.cache" "$HOME/Library/Caches/AudioUnitCache/com.apple.audiounits.sandboxed.cache"
 launchctl kickstart -k "gui/$(id -u)/com.apple.audio.AudioComponentRegistrar" 2>/dev/null || true
}
validate() {
 for attempt in {1..12}; do
  /usr/bin/auval -a > "$RUNNER_TEMP/love28-components.log" 2>&1 || true
  if awk -v t="$type" -v s="$subtype" -v m="$manufacturer" '$1==t && $2==s && $3==m {found=1} END {exit !found}' "$RUNNER_TEMP/love28-components.log"; then
   /usr/bin/auval -v "$type" "$subtype" "$manufacturer" > "$RUNNER_TEMP/love28-auval.log" 2>&1 && grep -Fq 'AU VALIDATION SUCCEEDED' "$RUNNER_TEMP/love28-auval.log" && return 0
  fi
  sleep 5
 done
 return 1
}
refresh
if ! validate; then
 # A fresh user registrar sometimes does not index system-wide AU on hosted runners.
 # Stage the exact installed bytes at the standard per-user AU path; no edits to the PKG.
 userdir="$HOME/Library/Audio/Plug-Ins/Components"
 mkdir -p "$userdir"
 userau="$userdir/LOVE EQ TRIAL.component"
 test ! -e "$userau"
 ditto "$au" "$userau"
 python3 ReleaseCenter/love28/verify_bundle.py "$au" "$userau"
 codesign --verify --deep --strict "$userau"
 refresh
 if ! validate; then
  cat "$RUNNER_TEMP/love28-components.log"
  if [[ -f "$RUNNER_TEMP/love28-auval.log" ]]; then cat "$RUNNER_TEMP/love28-auval.log"; fi
  exit 1
 fi
 echo "AU validation succeeded from identical per-user registration copy on disposable runner."
else
 echo "AU validation succeeded from system installation."
fi
cat "$RUNNER_TEMP/love28-auval.log"
