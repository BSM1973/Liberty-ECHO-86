"""Release Center smoke tests, no private Apple data required."""
from pathlib import Path
import json
import re
root=Path(__file__).resolve().parents[1]
catalog=json.loads((root/"catalog.json").read_text(encoding="utf-8"))
wf=(root.parent/".github/workflows/liberty-release-center.yml").read_text(encoding="utf-8")
mac=(root/"macos/sign_notarize.sh").read_text(encoding="utf-8")
windows=(root/"windows/Liberty.iss").read_text(encoding="utf-8")
assert set(catalog)=={"echo-86","pedal-legends","organix","magneto-legends"}
for slug,info in catalog.items():
    assert info["repository"].startswith("BSM1973/")
    assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+",info["version"])
    assert slug in wf
assert "actions/download-artifact@v4" in wf
assert "mac-build:" not in wf
assert "needs: select" in wf
assert "NO RECOMPILATION" in (root/"resolve.py").read_text(encoding="utf-8")
assert "inputs.build_windows == true" in wf
assert "default: false" in wf
assert "notarytool submit" in mac and "stapler staple" in mac
assert 'if [[ "$status" != "Accepted" ]]' in mac
assert "APPLE_NOTARY_APP_PASSWORD" in wf and "APPLE_P12_PASSWORD" in wf
assert "{commoncf64}\\VST3" in windows
assert "UNSIGNED" in wf and "SIGNED-NOTARIZED" in wf
assert catalog["organix"]["repository"] == "BSM1973/Liberty-Organix"
assert catalog["organix"]["product_name"] == "Organix"
assert catalog["organix"]["target"] == "Organix"
assert catalog["organix"]["version"] == "1.3.5"
assert 'on: ' in wf or "  push:" in wf
assert "Configure Organix universal AU/VST3" not in wf
assert "Configure Organix Windows x64 VST3 + integration tests" in wf
assert "RELEASE GATE — verify downloaded Windows installer EXE" in wf
assert "needs.select.outputs.slug != 'organix'" in wf  # only excludes generic CMake profile, not the Windows job
window_section=wf.split("  windows-build:",1)[1]
assert "    if: needs.select.outputs.slug != 'organix'" not in window_section
assert 'if: needs.select.outputs.slug == \'organix\'' in window_section
assert "[release magneto-legends]" in wf
assert catalog["magneto-legends"]["repository"] == "BSM1973/Liberty-Magneto-Legends"
assert re.fullmatch(r"[a-f0-9]{40}",catalog["magneto-legends"]["source_ref"])
assert len(catalog["magneto-legends"]["qualification_runs"]) == 3
assert "Require exact candidate CI approval before release" in wf
assert catalog["magneto-legends"]["macos_distribution_artifact"] == 16513031329
assert "Import exact approved Magneto distribution" in wf
assert "Checkout selected public Liberty plugin" not in wf.split("  sign-notarize:",1)[1].split("  windows-build:",1)[0]
assert "[release-center-maintenance]" in wf
assert "bash ReleaseCenter/macos/import_magneto.sh" in wf
assert "Configure Magneto Legends universal AU/VST3" not in wf
assert wf.count("ref: ${{ needs.select.outputs.source_ref }}") == 1
assert "cmake" not in wf.split("  sign-notarize:",1)[1].split("  windows-build:",1)[0].lower()
import os
import subprocess
import sys
import tempfile
with tempfile.TemporaryDirectory() as d:
    for slug in catalog:
        output = Path(d)/slug
        env = dict(os.environ, LIBERTY_PLUGIN=slug, LIBERTY_VERSION="", GITHUB_OUTPUT=str(output))
        result = subprocess.run([sys.executable, str(root/"resolve.py")], env=env, capture_output=True, text=True)
        if slug == "magneto-legends":
            assert result.returncode == 0, result.stderr
            assert "source_ref=c07fa313c1969c9f5c0c85b46e34eb067aba61a1" in output.read_text()
        else:
            assert result.returncode != 0 and not output.exists()
            assert "NO RECOMPILATION" in result.stderr
assert "needs: policy" in wf
print("PASS: Release Center catalog, isolation, notarization and fail-closed no-recompile gates")
