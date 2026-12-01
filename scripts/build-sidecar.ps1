$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
    Write-Host "==> Building frozen Python sidecar (PyInstaller --onedir)..." -ForegroundColor Cyan
    $DistPath = Join-Path $Root "build\pyinstaller-dist"
    $WorkPath = Join-Path $Root "build\pyinstaller-work"

    python -m PyInstaller --noconfirm --clean `
        (Join-Path $Root "packaging\sidecar.spec") `
        --distpath $DistPath `
        --workpath $WorkPath

    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller build failed with exit code $LASTEXITCODE"
    }

    $SidecarExe = Join-Path $DistPath "larcclipper-sidecar\larcclipper-sidecar.exe"
    if (-not (Test-Path $SidecarExe)) {
        throw "Expected sidecar executable not found: $SidecarExe"
    }

    Write-Host "==> Smoke-testing frozen sidecar (ping + detect_gpu + probe_dependencies)..." -ForegroundColor Cyan
    $SmokeInput = @(
        '{"id":"1","command":"ping","params":{}}'
        '{"id":"2","command":"detect_gpu","params":{}}'
        '{"id":"3","command":"probe_dependencies","params":{}}'
        '{"id":"4","command":"shutdown","params":{}}'
    ) -join "`n"

    $SmokeOutput = $SmokeInput | & $SidecarExe
    if ($LASTEXITCODE -ne 0) {
        throw "Frozen sidecar smoke test failed with exit code $LASTEXITCODE"
    }

    $SmokeText = ($SmokeOutput -join "`n")
    if ($SmokeText -notmatch '"status":"ok"' -or $SmokeText -notmatch '"version":"0.2.0"') {
        throw "Unexpected ping output from frozen sidecar: $SmokeText"
    }

    Write-Host "==> Frozen sidecar smoke test PASSED!" -ForegroundColor Green
    $DirSizeMb = [Math]::Round(((Get-ChildItem -Recurse -File (Split-Path $SidecarExe) | Measure-Object -Property Length -Sum).Sum / 1MB), 1)
    Write-Host "    Output: $SidecarExe (uncompressed dir: $DirSizeMb MB)" -ForegroundColor Gray
} finally {
    Pop-Location
}
