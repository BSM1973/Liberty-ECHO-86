#!/bin/bash
# Release Center: sign/notarize a previously verified data-only bank package.
set +x
set -euo pipefail
work=$1
for key in APPLE_DEVELOPER_ID_INSTALLER_P12_BASE64 APPLE_P12_PASSWORD APPLE_NOTARY_TEAM_ID IOS_ASC_PRIVATE_KEY IOS_ASC_KEY_ID IOS_ASC_ISSUER_ID IOS_TEAM_ID; do
  [[ -n "${!key:-}" ]] || { echo "::error::Release Center Apple configuration missing: $key"; exit 1; }
done
team=$(printf '%s' "$APPLE_NOTARY_TEAM_ID" | tr -d '[:space:]')
api_team=$(printf '%s' "$IOS_TEAM_ID" | tr -d '[:space:]')
api_key=$(printf '%s' "$IOS_ASC_KEY_ID" | tr -d '[:space:]')
issuer=$(printf '%s' "$IOS_ASC_ISSUER_ID" | tr -d '[:space:]')
[[ "$team" == "$api_team" && "$team" =~ ^[A-Z0-9]{10}$ && "$api_key" =~ ^[A-Z0-9]{10}$ && "$issuer" =~ ^[0-9a-fA-F-]{36}$ ]] || {
    echo "::error::Invalid or mismatched Apple signing and API configuration."; exit 1;
}
pack=$(cat "$work/pack-path.txt")
id=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["id"])' "$work/metadata.json")
version=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$work/metadata.json")
secret=$(mktemp -d "$RUNNER_TEMP/studio-notary.XXXXXXXX")
chmod 700 "$secret"
kc="$secret/keychain-db"
cleanup() { /usr/bin/security delete-keychain "$kc" >/dev/null 2>&1 || true; rm -rf "$secret"; }
trap cleanup EXIT
pass=$(/usr/bin/uuidgen)
export LC_ALL=en_US.UTF-8
umask 077
printf '%s' "$APPLE_DEVELOPER_ID_INSTALLER_P12_BASE64" | /usr/bin/base64 -D > "$secret/installer.p12"
printf '%s\n' "$IOS_ASC_PRIVATE_KEY" > "$secret/AuthKey.p8"
/usr/bin/security create-keychain -p "$pass" "$kc" >/dev/null
/usr/bin/security set-keychain-settings -lut 21600 "$kc"
/usr/bin/security unlock-keychain -p "$pass" "$kc"
/usr/bin/security list-keychains -d user -s "$kc"
/usr/bin/security default-keychain -s "$kc"
/usr/bin/security import "$secret/installer.p12" -k "$kc" -P "$APPLE_P12_PASSWORD" -T /usr/bin/pkgbuild >/dev/null
/usr/bin/security set-key-partition-list -S apple-tool:,apple: -s -k "$pass" "$kc" >/dev/null
identity=$(/usr/bin/security find-identity -v "$kc" | /usr/bin/awk -F '"' '/Developer ID Installer/{print $2; exit}')
[[ -n "$identity" ]] || { echo "::error::Developer ID Installer identity unavailable."; exit 1; }
# The files are prepared by the verified publisher; package has no scripts.
mkdir "$work/result"
pkg="$work/result/Liberty-SFZ-Reborn-$id-$version-macOS-SIGNED-NOTARIZED.pkg"
/usr/bin/pkgbuild --root "$pack" --install-location "/Library/Application Support/Liberty Music Software/Liberty SFZ Reborn/Libraries/$id" \
    --identifier "com.libertymusicsoftware.sfzreborn.library.$id" --version "$version" --ownership recommended --sign "$identity" "$pkg" > "$secret/pkgbuild.log" 2>&1 || { echo "::error::Signed library PKG creation failed."; exit 1; }
/usr/sbin/pkgutil --check-signature "$pkg" >/dev/null
receipt="$work/result/Apple-notarization.json"
if ! /usr/bin/xcrun notarytool submit "$pkg" --key "$secret/AuthKey.p8" --key-id "$api_key" --issuer "$issuer" \
    --wait --output-format json > "$receipt" 2> "$secret/notary.log"; then
    echo "::error::Apple notarization submission failed."; exit 1
fi
status=$(/usr/bin/plutil -extract status raw -o - "$receipt")
[[ "$status" == Accepted ]] || { echo "::error::Apple notarization was not accepted: $status"; exit 1; }
/usr/bin/xcrun stapler staple "$pkg" >/dev/null
/usr/bin/xcrun stapler validate "$pkg" >/dev/null
/usr/sbin/spctl --assess --type install "$pkg" >/dev/null
/usr/sbin/pkgutil --check-signature "$pkg" >/dev/null
echo "Apple accepted, stapled and Gatekeeper verified the private bank installer."
