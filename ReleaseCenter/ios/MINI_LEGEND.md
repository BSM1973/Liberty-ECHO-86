# Mini Legend — TestFlight
Pinned source 365ff9373f52229ac0123d20d85086f5cc870bb6 (seven green jobs,
48804335322). Separate product key mini-legend and environment ios-mini-legend.
Reuse existing repository iOS team, distribution identity and ASC API secrets
if valid; no changes to LOVE EQ product entry, script or environment.
Owner confirmed Apple IDs, App Group, ASC app record and two downloaded profiles.
Central diagnostic compiles pinned XcodeGen source on macos-26. Push runs
diagnostic for mini-legend only; manual workflow default remains love-eq.
Distribution remains manual and gated by diagnostic, no upload on push.
Create environment ios-mini-legend, restrict deployments to main; add ONLY
IOS_APP_PROFILE_BASE64 and IOS_AUV3_PROFILE_BASE64 as its environment secrets.
Check exact signed identifiers, app group, expiry and imported certificate.
Never overwrite LOVE EQ profiles or repository-wide certificate secrets.
Set product mini-legend, mode testflight, build_number 1 if unused.
Marketing version remains 0.1.2 (beta; ASC 1.0 storefront listing is separate).
Internal TestFlight only, no submission for public App Store review.
No credentials, archive or upload verified yet.
