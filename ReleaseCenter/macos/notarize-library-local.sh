#!/bin/bash
# Liberty Release Center — notarisation locale d'un PKG de banque privée.
# Le contenu ne quitte la machine que pour être soumis à Apple.
set -euo pipefail
[[ $# == 5 ]] || { echo "Usage: notarize-library-local.sh unsigned.pkg signed.pkg receipt.json identity keychain-profile" >&2; exit 2; }
input=$1 output=$2 receipt=$3 identity=$4 profile=$5
[[ -f "$input" && ! -e "$output" && ! -e "$receipt" && -n "$profile" && "$identity" == "Developer ID Installer:"* ]] || {
    echo "Vérifie le certificat Developer ID Installer, le profil du Trousseau et les chemins." >&2; exit 2;
}
tmp=$(/usr/bin/mktemp -d "$(dirname "$output")/.notary.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
pkg="$tmp/$(basename "$output")"
/usr/bin/productsign --sign "$identity" "$input" "$pkg"
/usr/sbin/pkgutil --check-signature "$pkg"
/usr/bin/xcrun notarytool submit "$pkg" --keychain-profile "$profile" --wait --output-format json > "$tmp/apple.json"
status=$(/usr/bin/plutil -extract status raw -o - "$tmp/apple.json")
if [[ "$status" != Accepted ]]; then
    cat "$tmp/apple.json" >&2
    echo "Apple n’a pas accepté la notarisation : $status" >&2
    exit 1
fi
/usr/bin/xcrun stapler staple "$pkg"
/usr/bin/xcrun stapler validate "$pkg"
/usr/sbin/spctl --assess --type install --verbose=2 "$pkg"
/usr/sbin/pkgutil --check-signature "$pkg"
mv -n "$tmp/apple.json" "$receipt"
mv -n "$pkg" "$output"
[[ -s "$output" && -s "$receipt" ]]
