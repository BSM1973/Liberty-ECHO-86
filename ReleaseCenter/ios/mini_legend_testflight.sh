#!/bin/bash
# Called in the pinned Mini Legend source root by the central release workflow.
set -euo pipefail
umask 077
: "${TEAM_ID:?}" "${ASC_KEY_ID:?}" "${ASC_ISSUER_ID:?}" "${ASC_KEY:?}" "${IOS_P12:?}" "${IOS_P12_PASSWORD:?}" "${IOS_APP_PROFILE:?}" "${IOS_AUV3_PROFILE:?}" "${BUILD_NUMBER:?}"
[[ "$BUILD_NUMBER" =~ ^[1-9][0-9]{0,3}$ ]]
MARKETING_VERSION="${MARKETING_VERSION:-0.1.2}"
INTERNAL_ONLY="${INTERNAL_ONLY:-true}"
[[ "$MARKETING_VERSION" =~ ^[0-9]+\.[0-9]+(\.[0-9]+)?$ ]]
[[ "$INTERNAL_ONLY" == true || "$INTERNAL_ONLY" == false ]]
TOOLS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
keydir=$(mktemp -d)
keychain="$keydir/signing.keychain-db"
profile_paths=()
cleanup(){
    security delete-keychain "$keychain" >/dev/null 2>&1 || true
    if (( ${#profile_paths[@]} )); then for path in "${profile_paths[@]}"; do rm -f "$path"; done; fi
    rm -rf "$keydir"
}
trap cleanup EXIT
key="$keydir/AuthKey_${ASC_KEY_ID}.p8"
printf '%s\n' "$ASC_KEY" > "$key"
printf '%s' "$IOS_P12" | base64 -D > "$keydir/distribution.p12"
printf '%s' "$IOS_APP_PROFILE" | base64 -D > "$keydir/app.mobileprovision"
printf '%s' "$IOS_AUV3_PROFILE" | base64 -D > "$keydir/auv3.mobileprovision"
keypass=$(openssl rand -hex 24)
security create-keychain -p "$keypass" "$keychain"
security set-keychain-settings -lut 3600 "$keychain"
security unlock-keychain -p "$keypass" "$keychain"
security import "$keydir/distribution.p12" -k "$keychain" -P "$IOS_P12_PASSWORD" -T /usr/bin/codesign >/dev/null
security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$keypass" "$keychain" >/dev/null
security list-keychains -d user -s "$keychain" "$HOME/Library/Keychains/login.keychain-db"
security find-identity -v -p codesigning "$keychain" > "$keydir/identities"
grep -q 'Apple Distribution' "$keydir/identities"
unset ASC_KEY IOS_P12 IOS_P12_PASSWORD IOS_APP_PROFILE IOS_AUV3_PROFILE
for kind in app auv3; do
    security cms -D -i "$keydir/$kind.mobileprovision" > "$keydir/$kind.plist"
done
# Validate provisioning before using the profiles or building.
python3 - "$keydir" "$TEAM_ID" <<'PY'
import datetime, hashlib, pathlib, plistlib, re, sys
d=pathlib.Path(sys.argv[1]); team=sys.argv[2]
ids=set(re.findall(r"\b[0-9A-F]{40}\b",(d/"identities").read_text()))
for kind,bundle in (("app","com.libertymusicsoftware.minilegend"),("auv3","com.libertymusicsoftware.minilegend.auv3")):
    p=plistlib.loads((d/(kind+".plist")).read_bytes()); e=p["Entitlements"]
    assert team in p["TeamIdentifier"]
    assert e["application-identifier"]==team+"."+bundle
    assert not e.get("get-task-allow",False) and not p.get("ProvisionedDevices") and not p.get("ProvisionsAllDevices",False)
    assert p["ExpirationDate"]>datetime.datetime.utcnow()
    assert "group.com.libertymusicsoftware.minilegend" in e["com.apple.security.application-groups"]
    assert any(hashlib.sha1(c).hexdigest().upper() in ids for c in p["DeveloperCertificates"]), "Profile does not match imported distribution identity"
    print("Validated distribution profile:",kind)
PY
mkdir -p "$HOME/Library/MobileDevice/Provisioning Profiles" "$HOME/Library/Developer/Xcode/UserData/Provisioning Profiles"
for kind in app auv3; do
    uuid=$(/usr/libexec/PlistBuddy -c 'Print UUID' "$keydir/$kind.plist")
    for dir in "$HOME/Library/MobileDevice/Provisioning Profiles" "$HOME/Library/Developer/Xcode/UserData/Provisioning Profiles"; do
        dest="$dir/$uuid.mobileprovision"
        [[ ! -e "$dest" ]] || { echo "Profile already exists on isolated runner"; exit 1; }
        cp "$keydir/$kind.mobileprovision" "$dest"
        profile_paths+=("$dest")
    done
done
# Configure per-target manual signing in the ephemeral checkout only.
python3 - "$keydir" "$TEAM_ID" <<'PY'
import json,pathlib,plistlib,sys
d=pathlib.Path(sys.argv[1]); team=sys.argv[2]
p=pathlib.Path("ios/project.yml"); s=p.read_text()
for kind,bundle in (("app","com.libertymusicsoftware.minilegend"),("auv3","com.libertymusicsoftware.minilegend.auv3")):
    profile=plistlib.loads((d/(kind+".plist")).read_bytes())
    marker="        PRODUCT_BUNDLE_IDENTIFIER: "+bundle+"\n"
    assert s.count(marker)==1
    s=s.replace(marker,marker+"        CODE_SIGN_STYLE: Manual\n        DEVELOPMENT_TEAM: "+json.dumps(team)+"\n        CODE_SIGN_IDENTITY: Apple Distribution\n        PROVISIONING_PROFILE_SPECIFIER: "+json.dumps(profile["Name"])+"\n")
p.write_text(s)
PY
(cd ios && xcodegen generate)
archive="$PWD/build-ios-release/Mini-Legend.xcarchive"
mkdir -p build-ios-release ios-distribution
xcodebuild -project ios/LibertyMiniLegend.xcodeproj -scheme LibertyMiniLegend -configuration Release -destination 'generic/platform=iOS' -archivePath "$archive" CURRENT_PROJECT_VERSION="$BUILD_NUMBER" MARKETING_VERSION="$MARKETING_VERSION" archive
app="$archive/Products/Applications/LibertyMiniLegend.app"
codesign --verify --deep --strict "$app"
python3 "$TOOLS/verify_mini_legend.py" "$app" "$BUILD_NUMBER" signed "$MARKETING_VERSION" > ios-distribution/build-info.txt
options="$keydir/ExportOptions.plist"
python3 - "$options" "$keydir" "$TEAM_ID" <<'PY'
import pathlib,plistlib,sys
out,d,team=sys.argv[1:]; d=pathlib.Path(d)
profiles={}
for kind,bundle in (("app","com.libertymusicsoftware.minilegend"),("auv3","com.libertymusicsoftware.minilegend.auv3")):
    profiles[bundle]=plistlib.loads((d/(kind+".plist")).read_bytes())["UUID"]
with open(out,"wb") as f:
    plistlib.dump(dict(method="app-store-connect",destination="export",signingStyle="manual",teamID=team,manageAppVersionAndBuildNumber=False,provisioningProfiles=profiles,signingCertificate="Apple Distribution"),f)
PY
xcodebuild -exportArchive -archivePath "$archive" -exportPath "$PWD/ios-distribution" -exportOptionsPlist "$options"
ipa=$(find ios-distribution -maxdepth 1 -name '*.ipa' -print -quit)
test -n "$ipa"
(cd ios-distribution && shasum -a 256 ./*.ipa > SHA256SUMS.txt)
if [[ "${UPLOAD:-false}" == true ]]; then
    # Export/upload the existing archive; do not rebuild. Explicit audience policy.
    python3 - "$options" "$INTERNAL_ONLY" <<'PY'
import plistlib,sys
p=sys.argv[1]
with open(p,"rb") as f: d=plistlib.load(f)
d["destination"]="upload"
d["testFlightInternalTestingOnly"]=sys.argv[2]=="true"
with open(p,"wb") as f: plistlib.dump(d,f)
PY
    xcodebuild -exportArchive -archivePath "$archive" -exportPath "$PWD/build-ios-release/upload" -exportOptionsPlist "$options" -allowProvisioningUpdates -authenticationKeyPath "$key" -authenticationKeyID "$ASC_KEY_ID" -authenticationKeyIssuerID "$ASC_ISSUER_ID"
fi
