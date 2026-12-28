param(
    [switch]$SkipSidecar,
    [string]$Version = "0.5.6"
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
    $SidecarDir = Join-Path $Root "build\pyinstaller-dist\larcclipper-sidecar"
    $SidecarExe = Join-Path $SidecarDir "larcclipper-sidecar.exe"

    if (-not $SkipSidecar -or -not (Test-Path $SidecarExe)) {
        & (Join-Path $Root "scripts\build-sidecar.ps1")
        if ($LASTEXITCODE -ne 0) { throw "Sidecar build failed." }
    }

    Write-Host "==> Building React frontend production bundle..." -ForegroundColor Cyan
    npm run build
    if ($LASTEXITCODE -ne 0) { throw "Frontend build failed." }

    $CargoToolchainArgs = @()
    $WindresCmd = Get-Command windres -ErrorAction SilentlyContinue
    if (-not $WindresCmd) {
        $MingwBin = Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\MartinStorsjo.LLVM-MinGW.UCRT*" -Directory -ErrorAction SilentlyContinue |
            ForEach-Object { Get-ChildItem $_.FullName -Filter "llvm-mingw*" -Directory -ErrorAction SilentlyContinue } |
            ForEach-Object { Join-Path $_.FullName "bin" } |
            Where-Object { Test-Path (Join-Path $_ "windres.exe") } |
            Select-Object -First 1
        if ($MingwBin) {
            $env:PATH = "$MingwBin;$env:PATH"
            $WindresCmd = Get-Command windres -ErrorAction SilentlyContinue
        }
    }
    if ($WindresCmd -and $WindresCmd.Source -match "ucrt") {
        $InstalledToolchains = (& rustup toolchain list 2>$null) -join "`n"
        if ($InstalledToolchains -match "stable-x86_64-pc-windows-gnullvm") {
            $CargoToolchainArgs = @("+stable-x86_64-pc-windows-gnullvm")
            Write-Host "==> Using Rust toolchain stable-x86_64-pc-windows-gnullvm (matching LLVM-MinGW UCRT)" -ForegroundColor Gray
        }
    }

    Write-Host "==> Building Tauri 2 release app (--features custom-protocol)..." -ForegroundColor Cyan
    & cargo @CargoToolchainArgs build --release --features custom-protocol --manifest-path (Join-Path $Root "src-tauri\Cargo.toml")
    if ($LASTEXITCODE -ne 0) { throw "Tauri release build failed." }

    $TauriReleaseDir = Join-Path $Root "src-tauri\target\release"
    $AppExe = Join-Path $TauriReleaseDir "larcclipper-pro.exe"
    $WebViewDll = Join-Path $TauriReleaseDir "WebView2Loader.dll"
    if (-not (Test-Path $AppExe)) { throw "Missing Tauri release app: $AppExe" }
    $HasWebViewDll = Test-Path $WebViewDll

    Write-Host "==> Building zero-DLL single-EXE launcher..." -ForegroundColor Cyan
    & cargo @CargoToolchainArgs build --release --manifest-path (Join-Path $Root "launcher\Cargo.toml")
    if ($LASTEXITCODE -ne 0) { throw "Launcher build failed." }

    $LauncherExe = Join-Path $Root "launcher\target\release\larcclipper-launcher.exe"
    if (-not (Test-Path $LauncherExe)) { throw "Missing launcher exe: $LauncherExe" }

    Write-Host "==> Staging runtime payload and packing SFX ZIP..." -ForegroundColor Cyan
    $StageDir = Join-Path $Root "build\payload-stage"
    if (Test-Path $StageDir) { Remove-Item -Recurse -Force $StageDir }
    New-Item -ItemType Directory -Path $StageDir | Out-Null

    Copy-Item $AppExe (Join-Path $StageDir "larcclipper-app.exe")
    if ($HasWebViewDll) {
        Copy-Item $WebViewDll (Join-Path $StageDir "WebView2Loader.dll")
    }
    Copy-Item -Recurse $SidecarDir (Join-Path $StageDir "sidecar")

    $PayloadZip = Join-Path $Root "build\single_exe_payload.zip"
    $ReleaseDir = Join-Path $Root "release"
    New-Item -ItemType Directory -Force -Path $ReleaseDir | Out-Null
    $OutMainExe = Join-Path $ReleaseDir "LarcClipper Pro.exe"
    $OutVersionedExe = Join-Path $ReleaseDir "LarcClipper-Pro-v$Version-windows-x64.exe"
    $OutSums = Join-Path $ReleaseDir "SHA256SUMS.txt"

    $PackScript = @"
import hashlib, os, shutil, sys, zipfile
from pathlib import Path

stage_dir = Path(sys.argv[1])
payload_zip = Path(sys.argv[2])
launcher_exe = Path(sys.argv[3])
out_main = Path(sys.argv[4])
out_ver = Path(sys.argv[5])
version = sys.argv[6]

files = sorted(p for p in stage_dir.rglob("*") if p.is_file())
h = hashlib.sha256()
for f in files:
    rel = f.relative_to(stage_dir).as_posix()
    h.update(rel.encode("utf-8"))
    with f.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)

tag_hash = h.hexdigest()[:12]
comment = f"larcclipper:v{version}-{tag_hash}".encode("utf-8")

STORED_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".mp3", ".woff2", ".zip", ".gz", ".bz2", ".xz", ".7z"}
with zipfile.ZipFile(payload_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
    zf.comment = comment
    for f in files:
        rel = f.relative_to(stage_dir).as_posix()
        comp = zipfile.ZIP_STORED if f.suffix.lower() in STORED_EXTS else zipfile.ZIP_DEFLATED
        zf.write(f, arcname=rel, compress_type=comp)

# Concatenate PE launcher stub + ZIP archive -> single standalone SFX .exe
with out_main.open("wb") as dst:
    dst.write(launcher_exe.read_bytes())
    with payload_zip.open("rb") as src:
        for chunk in iter(lambda: src.read(1 << 20), b""):
            dst.write(chunk)

# Verify combined .exe is a valid ZIP archive with expected comment
with zipfile.ZipFile(out_main, "r") as zcheck:
    assert zcheck.comment == comment, f"Comment mismatch: {zcheck.comment!r}"
    names = zcheck.namelist()
    assert "larcclipper-app.exe" in names
    assert "sidecar/larcclipper-sidecar.exe" in names

shutil.copy2(out_main, out_ver)
size_mb = out_main.stat().st_size / (1024 * 1024)
print(f"PACK_OK tag=v{version}-{tag_hash} files={len(names)} size_mb={size_mb:.2f}")
"@

    $TmpPy = Join-Path $Root "build\pack_single_exe.py"
    Set-Content -Path $TmpPy -Value $PackScript -Encoding UTF8
    python $TmpPy $StageDir $PayloadZip $LauncherExe $OutMainExe $OutVersionedExe $Version
    if ($LASTEXITCODE -ne 0) { throw "Single-EXE packing failed." }

    $HashMain = (Get-FileHash -Algorithm SHA256 $OutMainExe).Hash.ToLowerInvariant()
    $HashVer = $HashMain
    @(
        "$HashVer  LarcClipper-Pro-v$Version-windows-x64.exe"
        "$HashMain  LarcClipper Pro.exe"
    ) | Set-Content -Path $OutSums -Encoding ASCII

    Write-Host "==> Single-EXE Build COMPLETE!" -ForegroundColor Green
    Write-Host "    $OutMainExe"
    Write-Host "    $OutVersionedExe"
    Write-Host "    SHA256: $HashVer"
} finally {
    Pop-Location
}
