import pathlib, plistlib, subprocess, sys
app=pathlib.Path(sys.argv[1])
build=sys.argv[2]
signed=sys.argv[3]=="signed"
version=sys.argv[4] if len(sys.argv)>4 else "0.1.2"
ext=app/"PlugIns/MiniLegendAU.appex"
group="group.com.libertymusicsoftware.minilegend"
def load(p):
    with open(p,"rb") as f: return plistlib.load(f)
for bundle,identifier in ((app,"com.libertymusicsoftware.minilegend"),(ext,"com.libertymusicsoftware.minilegend.auv3")):
    p=load(bundle/"Info.plist")
    assert p["CFBundleIdentifier"]==identifier
    assert p["CFBundleShortVersionString"]==version and p["CFBundleVersion"]==build
    assert p["MinimumOSVersion"]=="16.0" and set(p["UIDeviceFamily"])=={1,2}
    subprocess.run(["xcrun","lipo",str(bundle/p["CFBundleExecutable"]),"-verify_arch","arm64"],check=True)
    m=load(bundle/"PrivacyInfo.xcprivacy")
    assert m["NSPrivacyTracking"] is False
    if signed:
        profile=subprocess.check_output(["security","cms","-D","-i",str(bundle/"embedded.mobileprovision")])
        ent=plistlib.loads(profile)["Entitlements"]
        assert ent["application-identifier"].endswith("."+identifier)
        assert not ent.get("get-task-allow",False)
        assert group in ent["com.apple.security.application-groups"]
        actual=plistlib.loads(subprocess.check_output(["codesign","-d","--entitlements",":-",str(bundle)],stderr=subprocess.DEVNULL))
        assert group in actual["com.apple.security.application-groups"]
        assert actual["application-identifier"]==ent["application-identifier"]
    else:
        assert not (bundle/"embedded.mobileprovision").exists()
    print(identifier,version,build)
a=load(app/"Info.plist")
assert (app/"Assets.car").is_file()
assert a["CFBundleIcons"]["CFBundlePrimaryIcon"].get("CFBundleIconName")=="AppIcon" or a["CFBundleIcons"]["CFBundlePrimaryIcon"].get("CFBundleIconFiles")
e=load(ext/"Info.plist")["NSExtension"]
assert e["NSExtensionPointIdentifier"]=="com.apple.AudioUnit-UI"
assert e["NSExtensionPrincipalClass"]=="MiniLegendFactory"
c=e["NSExtensionAttributes"]["AudioComponents"][0]
assert (c["type"],c["subtype"],c["manufacturer"])==("aumu","LMlg","LbMS")
print("PASS Mini Legend bundle checks")

# Prevent repeat of App Store Connect rejection 90474 in either diagnostic
# or signed archive. Explicit arrays required, not a string.
orientations={"UIInterfaceOrientationPortrait","UIInterfaceOrientationPortraitUpsideDown",
              "UIInterfaceOrientationLandscapeLeft","UIInterfaceOrientationLandscapeRight"}
for key in ("UISupportedInterfaceOrientations","UISupportedInterfaceOrientations~ipad"):
    assert isinstance(a.get(key),list) and set(a[key])==orientations, "Missing orientations: "+key
print("PASS Apple upload orientation preflight 90474")
