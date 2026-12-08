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

    Write-Host "==> Smoke-testing frozen sidecar (ping + detect_gpu + probe_dependencies + self_check)..." -ForegroundColor Cyan
    $SmokeInput = @(
        '{"id":"1","command":"ping","params":{}}'
        '{"id":"2","command":"detect_gpu","params":{}}'
        '{"id":"3","command":"probe_dependencies","params":{}}'
        '{"id":"4","command":"self_check","params":{}}'
        '{"id":"5","command":"shutdown","params":{}}'
    ) -join "`n"

    $SmokeLines = $SmokeInput | & $SidecarExe 2>$null
    if ($LASTEXITCODE -ne 0) {
        throw "Frozen sidecar smoke test failed with exit code $LASTEXITCODE"
    }

    $Responses = @{}
    foreach ($ln in $SmokeLines) {
        if ([string]::IsNullOrWhiteSpace($ln)) { continue }
        try {
            $obj = $ln | ConvertFrom-Json
            if ($obj.type -eq "response") { $Responses[$obj.id] = $obj }
        } catch { }
    }
    foreach ($reqId in @("1", "2", "3", "4", "5")) {
        if (-not $Responses.ContainsKey($reqId) -or -not $Responses[$reqId].ok) {
            throw "Frozen sidecar command id=$reqId failed: $($SmokeLines -join "`n")"
        }
    }
    if ($Responses["1"].data.status -ne "ok") {
        throw "Unexpected ping output from frozen sidecar."
    }
    if (-not $Responses["4"].data.ok -or -not $Responses["4"].data.modules.mediapipe_vision -or [int]$Responses["4"].data.bundled_fonts_count -lt 5) {
        throw "Frozen sidecar self_check failed (mediapipe/core modules/bundled fonts): $($Responses["4"].data | ConvertTo-Json -Compress)"
    }

    Write-Host "==> Frozen sidecar smoke test PASSED! (v$($Responses["1"].data.version), mediapipe_vision=$($Responses["4"].data.modules.mediapipe_vision), bundled_fonts=$($Responses["4"].data.bundled_fonts_count))" -ForegroundColor Green
    $DirSizeMb = [Math]::Round(((Get-ChildItem -Recurse -File (Split-Path $SidecarExe) | Measure-Object -Property Length -Sum).Sum / 1MB), 1)
    Write-Host "    Output: $SidecarExe (uncompressed dir: $DirSizeMb MB)" -ForegroundColor Gray
} finally {
    Pop-Location
}
