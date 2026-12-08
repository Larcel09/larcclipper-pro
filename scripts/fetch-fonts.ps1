$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Root = Split-Path -Parent $PSScriptRoot
$FontsDir = Join-Path $Root "assets\fonts"
New-Item -ItemType Directory -Force -Path $FontsDir | Out-Null

$DirectFonts = @(
    @{
        File = "PlusJakartaSans-ExtraBold.ttf"
        Url  = "https://github.com/tokotype/PlusJakartaSans/raw/master/fonts/ttf/PlusJakartaSans-ExtraBold.ttf"
    },
    @{
        File = "Montserrat-Black.ttf"
        Url  = "https://github.com/JulietaUla/Montserrat/raw/master/fonts/ttf/Montserrat-Black.ttf"
    },
    @{
        File = "Anton-Regular.ttf"
        Url  = "https://github.com/google/fonts/raw/main/ofl/anton/Anton-Regular.ttf"
    },
    @{
        File = "BebasNeue-Regular.ttf"
        Url  = "https://github.com/google/fonts/raw/main/ofl/bebasneue/BebasNeue-Regular.ttf"
    }
)

foreach ($entry in $DirectFonts) {
    $Dest = Join-Path $FontsDir $entry.File
    Write-Host "==> Downloading $($entry.File)..." -ForegroundColor Cyan
    Invoke-WebRequest -Uri $entry.Url -OutFile $Dest -UseBasicParsing
    $Size = (Get-Item $Dest).Length
    if ($Size -le 20480) {
        throw "Downloaded font $($entry.File) is unexpectedly small ($Size bytes)."
    }
    Write-Host "    Saved $($entry.File) ($Size bytes)" -ForegroundColor Green
}

# Inter static bold TTF comes from the official rsms/inter release archive (extras/ttf/Inter-Bold.ttf)
$InterZip = Join-Path $env:TEMP "larcclipper_inter_4_1.zip"
$InterOut = Join-Path $FontsDir "Inter-Bold.ttf"
$InterUrl = "https://github.com/rsms/inter/releases/download/v4.1/Inter-4.1.zip"
Write-Host "==> Downloading Inter-Bold.ttf from official rsms/inter v4.1 release..." -ForegroundColor Cyan
try {
    Invoke-WebRequest -Uri $InterUrl -OutFile $InterZip -UseBasicParsing
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $Archive = [System.IO.Compression.ZipFile]::OpenRead($InterZip)
    try {
        $Entry = $Archive.Entries | Where-Object { $_.FullName -eq "extras/ttf/Inter-Bold.ttf" } | Select-Object -First 1
        if (-not $Entry) {
            throw "Could not find extras/ttf/Inter-Bold.ttf inside Inter-4.1.zip"
        }
        [System.IO.Compression.ZipFileExtensions]::ExtractToFile($Entry, $InterOut, $true)
    } finally {
        $Archive.Dispose()
    }
    $InterSize = (Get-Item $InterOut).Length
    if ($InterSize -le 20480) {
        throw "Extracted Inter-Bold.ttf is unexpectedly small ($InterSize bytes)."
    }
    Write-Host "    Saved Inter-Bold.ttf ($InterSize bytes)" -ForegroundColor Green
} finally {
    if (Test-Path $InterZip) {
        Remove-Item -Force $InterZip -ErrorAction SilentlyContinue
    }
}

Write-Host "==> Verifying all 5 SIL OFL fonts with Python Pillow..." -ForegroundColor Cyan
python -c "
from pathlib import Path
from PIL import ImageFont
fonts_dir = Path(r'$FontsDir')
expected = [
    'PlusJakartaSans-ExtraBold.ttf',
    'Montserrat-Black.ttf',
    'Anton-Regular.ttf',
    'BebasNeue-Regular.ttf',
    'Inter-Bold.ttf',
]
for name in expected:
    p = fonts_dir / name
    assert p.is_file() and p.stat().st_size > 20480, f'Missing or too small: {p}'
    f = ImageFont.truetype(str(p), size=48)
    print(f'VERIFIED {name}: {p.stat().st_size} bytes -> {f.getname()}')
"
if ($LASTEXITCODE -ne 0) {
    throw "Font verification with Pillow failed."
}

Write-Host "==> All 5 OFL fonts fetched and verified in $FontsDir" -ForegroundColor Green
