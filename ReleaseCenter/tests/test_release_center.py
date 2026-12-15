"""Release Center smoke tests, no private Apple data required."""
from pathlib import Path
import json
import re
root=Path(__file__).resolve().parents[1]
catalog=json.loads((root/"catalog.json").read_text(encoding="utf-8"))
wf=(root.parent/".github/workflows/liberty-release-center.yml").read_text(encoding="utf-8")
mac=(root/"macos/sign_notarize.sh").read_text(encoding="utf-8")
windows=(root/"windows/Liberty.iss").read_text(encoding="utf-8")
assert set(catalog)=={"echo-86","pedal-legends","organix","magneto-legends","spectral-studio","vocal-studio"}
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
assert "Import exact approved distribution" in wf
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
        if slug in {"magneto-legends", "spectral-studio", "vocal-studio"}:
            assert result.returncode == 0, result.stderr
            assert f"source_ref={catalog[slug]['source_ref']}" in output.read_text()
            assert f"source_run={catalog[slug]['qualification_runs'][0]}" in output.read_text()
        else:
            assert result.returncode != 0 and not output.exists()
            assert "NO RECOMPILATION" in result.stderr
assert "needs: policy" in wf
spectral = catalog["spectral-studio"]
assert spectral["repository"] == "BSM1973/Liberty-Spectral-Studio"
assert spectral["product_name"] == "Liberty Spectral Studio"
assert spectral["standalone"] is True
assert spectral["version"] in {"0.1.1", "0.1.2", "0.1.3"}
assert re.fullmatch(r"[a-f0-9]{40}", spectral["source_ref"])
assert len(spectral["qualification_runs"]) == 1 and spectral["qualification_runs"][0] > 0
assert spectral["macos_distribution_artifact"] > 0 and spectral["windows_distribution_artifact"] > 0
assert re.fullmatch(r"sha256:[a-f0-9]{64}", spectral["macos_distribution_digest"])
assert re.fullmatch(r"sha256:[a-f0-9]{64}", spectral["windows_distribution_digest"])
if spectral["version"] == "0.1.1":
    assert spectral["windows_source_run"] == 49286734667
    assert spectral["windows_qualification"]["successful_jobs"]["Windows x64 VST3 Standalone"] == 151643979727
else:
    if spectral.get("qualification_mode") == "reviewed-windows-only-fix":
        assert spectral["source_ref"] == "f3c465740e721f4dd6d86f2bf1a87d1656edd473"
        assert spectral["windows_source_ref"] == "1209c68c06e542a59c25e20f8d76551f1b9e22d0"
        assert spectral["qualification_runs"] == [49320016646]
        assert spectral["windows_source_run"] == 49322869102
        assert spectral["macos_qualification"]["run_conclusion"] == "failure"
        assert spectral["windows_qualification"]["run_conclusion"] == "success"
    else:
        assert spectral["source_ref"] == spectral["windows_source_ref"]
        assert spectral["qualification_runs"] == [spectral["windows_source_run"]]
        assert spectral["windows_qualification"] == {"run_conclusion": "success"}
assert "[release spectral-studio]" in wf
assert "python3 ReleaseCenter/import_spectral.py macos" in wf
assert "python ReleaseCenter/import_spectral.py windows" in wf
assert "needs.select.outputs.slug != 'spectral-studio'" in wf.split("  windows-build:",1)[1]
assert "cmake -" not in wf.split("  windows-package:",1)[1].lower()
assert "cancel-in-progress: false" in wf
assert "run-id: ${{ needs.select.outputs.windows_source_run }}" in wf
for step_name, upload_step in (
    ("Verify downloaded signed package", "publishedMac"),
    ("Download the actual published Windows installer", "windowsInstaller"),
    ("Download published Windows installer", "publishedWindows"),
):
    step = wf.split(f"      - name: {step_name}\n", 1)[1].split("      - name:", 1)[0]
    assert "github-token: ${{ github.token }}" in step
    assert "repository: ${{ github.repository }}" in step
    assert "run-id: ${{ github.run_id }}" in step
    assert "artifact-ids: ${{ steps." + upload_step + ".outputs.artifact-id }}" in step
assert "LIBERTY_STANDALONE" in mac and "app.zip:app:Applications" in mac
assert "spectral-installer-scripts" in mac
assert (root/"macos/spectral-installer-scripts/postinstall").stat().st_mode & 0o111
print("PASS: Release Center catalog, isolation, notarization and fail-closed no-recompile gates")

vocal = catalog["vocal-studio"]
assert vocal["repository"] == "BSM1973/Liberty-Vocal-Studio" and vocal["version"] == "1.0.2"
assert vocal["source_ref"] == "6f2c153c649991127f0e0aa72c4bccfa545164af"
assert vocal["qualification_runs"] == [49351495534]
assert vocal["windows_source_run"] == 49492537229
assert vocal["installer_qualification_run"] == 49492605921
assert "python3 ReleaseCenter/import_vocal_studio.py" in wf
assert "python ReleaseCenter/import_vocal_windows.py" in wf
assert "needs.select.outputs.slug != 'vocal-studio'" in wf
assert "[release vocal-studio]" in wf
assert "cmake -" not in wf.split("  windows-vocal-package:",1)[1].lower()
