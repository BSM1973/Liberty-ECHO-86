#!/usr/bin/env bash
# Import already qualified universal bundles; never build or execute plugin code.
set -euo pipefail
: "${LIBERTY_SOURCE_REF:?}"
: "${LIBERTY_VERSION:?}"
archive="MagnetoLegends-$LIBERTY_VERSION-macOS-test.zip"
(cd approved-distribution && shasum -a 256 -c SHA256SUMS.txt)
mkdir -p imported-magneto incoming
/usr/bin/ditto -x -k "approved-distribution/$archive" imported-magneto
root="imported-magneto/stage"
grep -Fx "commit=$LIBERTY_SOURCE_REF" "$root/BUILD.txt"
grep -Fx "version=$LIBERTY_VERSION" "$root/BUILD.txt"
grep -Fx 'platform=macOS-universal' "$root/BUILD.txt"
for spec in "AU:component:au.zip" "VST3:vst3:vst3.zip"; do
  IFS=: read -r format ext zip <<< "$spec"
  bundle="$root/$format/MAGNETO LEGENDS.$ext"
  test -d "$bundle"
  plist="$bundle/Contents/Info.plist"
  /usr/bin/plutil -lint "$plist"
  exe=$(/usr/libexec/PlistBuddy -c 'Print CFBundleExecutable' "$plist")
  test -x "$bundle/Contents/MacOS/$exe"
  /usr/bin/lipo "$bundle/Contents/MacOS/$exe" -verify_arch arm64 x86_64
  test "$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$plist")" = "$LIBERTY_VERSION"
  /usr/bin/codesign --verify --strict --verbose=2 "$bundle"
  if [[ "$ext" == component ]]; then
    test "$(/usr/libexec/PlistBuddy -c 'Print AudioComponents:0:type' "$plist")" = aufx
    test "$(/usr/libexec/PlistBuddy -c 'Print AudioComponents:0:subtype' "$plist")" = MgLg
    test "$(/usr/libexec/PlistBuddy -c 'Print AudioComponents:0:manufacturer' "$plist")" = Lbms
  else
    test -s "$bundle/Contents/Resources/moduleinfo.json"
  fi
  /usr/bin/ditto -c -k --keepParent "$bundle" "incoming/$zip"
  /usr/bin/unzip -tq "incoming/$zip"
done
echo "Exact qualified Universal AU and VST3 imported without recompilation."
