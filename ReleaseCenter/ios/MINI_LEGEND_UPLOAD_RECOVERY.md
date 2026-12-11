# Mini Legend — upload validation recovery
Run 48828849204: profiles app and AUv3 valid; imported Apple Distribution
certificate matches profiles; archive and export successful. Apple rejected
upload with code 90474, no interface orientations. No profile, secret,
certificate, app group, team or bundle ID change needed. Pin new product
commit 063a51f250a19af146cfcde2c9bc125b26914ed7, orientation plist only plus
test/documentation. Pin is awaiting native/device/simulator CI and central
diagnostic; central diagnostic explicitly checks both orientation arrays
before any signing. Signed archive uses same check. Preserve successfully
exported Mini Legend IPA and checksum as artifact even if upload fails, to
permit manual upload if appropriate rather than repeating compilation.
Do not reuse the previous rejected IPA: it lacks required orientations.
LOVE EQ source and signing behavior unchanged. No automatic upload.
Manual testflight dispatch still required. Use build 2 as a conservative
new number for the next upload attempt, not a new marketing version.
