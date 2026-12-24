<#
Builds Media Converter: dependencies, tests, executable, portable zip, installer.
Usage:  .\build.ps1 [-SkipTests] [-WorkDir C:\short\path]
Results are written to dist\. Requires Python 3.12 or newer.
#>
param([switch]$SkipTests, [string]$WorkDir = "$PSScriptRoot\build")
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Set-Location $PSScriptRoot

function Assert-Exit($what) { if ($LASTEXITCODE) { throw "$what failed (exit code $LASTEXITCODE)" } }
function Get-Pinned($url, $sha256, $file) {
    if (-not (Test-Path $file)) { Invoke-WebRequest $url -OutFile $file -UseBasicParsing }
    if ((Get-FileHash $file -Algorithm SHA256).Hash -ne $sha256) {
        Remove-Item $file
        throw "Checksum mismatch: $url"
    }
}

New-Item -ItemType Directory -Force vendor, dist, $WorkDir | Out-Null
$version = [regex]::Match((Get-Content media_converter\__init__.py -Raw), '"(.+?)"').Groups[1].Value

# --- Dependencies ---
$py = "$WorkDir\venv\Scripts\python.exe"
if (-not (Test-Path $py)) { python -m venv "$WorkDir\venv"; Assert-Exit 'venv' }
& $py -m pip install --quiet --disable-pip-version-check -r requirements.txt; Assert-Exit 'pip'

$ffmpegVersion = '9.1'
if (-not (Test-Path vendor\ffmpeg\README.txt)) {
    Get-Pinned "https://github.com/GyanD/codexffmpeg/releases/download/$ffmpegVersion/ffmpeg-$ffmpegVersion-essentials_build.zip" `
        'b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd' vendor\ffmpeg.zip
    Expand-Archive vendor\ffmpeg.zip vendor\unzipped -Force
    $root = "vendor\unzipped\ffmpeg-$ffmpegVersion-essentials_build"
    New-Item -ItemType Directory -Force vendor\ffmpeg | Out-Null
    Copy-Item "$root\bin\ffmpeg.exe", "$root\bin\ffprobe.exe" vendor\ffmpeg
    Copy-Item "$root\LICENSE" vendor\ffmpeg\LICENSE.txt
    Copy-Item "$root\README.txt" vendor\ffmpeg
    Remove-Item -Recurse -Force vendor\unzipped
}

# --- Tests ---
if (-not $SkipTests) { & $py -m unittest tests.test_engine tests.test_app; Assert-Exit 'Tests' }

# --- Executable ---
$v = ($version -replace '\.', ', ') + ', 0'
@"
VSVersionInfo(ffi=FixedFileInfo(filevers=($v), prodvers=($v)), kids=[
 StringFileInfo([StringTable('040904B0', [
  StringStruct('FileDescription', 'Media Converter'), StringStruct('ProductName', 'Media Converter'),
  StringStruct('FileVersion', '$version'), StringStruct('ProductVersion', '$version'),
  StringStruct('OriginalFilename', 'MyAudioConverter.exe'),
  StringStruct('LegalCopyright', 'Media Converter contributors, MIT License')])]),
 VarFileInfo([VarStruct('Translation', [1033, 1200])])])
"@ | Out-File "$WorkDir\version.txt" -Encoding utf8
& $py -m PyInstaller --noconfirm --clean --log-level WARN --windowed --onedir --noupx `
    --name MyAudioConverter --icon "$PSScriptRoot\assets\icon.ico" `
    --version-file "$WorkDir\version.txt" --paths $PSScriptRoot `
    --add-data "$PSScriptRoot\assets\icon.ico;assets" `
    --add-data "$PSScriptRoot\vendor\ffmpeg;ffmpeg" `
    --distpath "$WorkDir\out" --workpath "$WorkDir\work" --specpath $WorkDir `
    media_converter\__main__.py
Assert-Exit 'PyInstaller'
$app = "$WorkDir\out\MyAudioConverter"

# --- License texts ---
$lic = New-Item -ItemType Directory -Force "$app\licenses"
$site = "$WorkDir\venv\Lib\site-packages"
$base = & $py -c "import sys; print(sys.base_prefix)"
Copy-Item LICENSE "$lic\MediaConverter.txt"
Copy-Item THIRD_PARTY_NOTICES.md $lic
Copy-Item licenses\tkdnd.txt $lic
Copy-Item vendor\ffmpeg\LICENSE.txt "$lic\FFmpeg-GPLv3.txt"
Copy-Item vendor\ffmpeg\README.txt "$lic\FFmpeg-build-info.txt"
Copy-Item "$base\LICENSE.txt" "$lic\Python.txt"
Copy-Item "$base\tcl\tk8.6\license.terms" "$lic\TclTk.txt"
Copy-Item "$site\yt_dlp-*.dist-info\licenses\LICENSE" "$lic\yt-dlp.txt"
Copy-Item "$site\tkinterdnd2-*.dist-info\licenses\LICENSE" "$lic\tkinterdnd2.txt"
Copy-Item "$site\certifi-*.dist-info\licenses\LICENSE" "$lic\certifi.txt"

# --- Check the packaged application itself ---
$log = "$WorkDir\self-test.txt"
$test = Start-Process "$app\MyAudioConverter.exe" -ArgumentList '--self-test', "`"$log`"" -Wait -PassThru
Get-Content $log
if ($test.ExitCode) { throw 'The packaged application failed its self-test' }

# --- Portable zip and installer ---
Remove-Item dist\* -Recurse -Force
$portable = "dist\MediaConverter-$version-portable.zip"
Compress-Archive $app $portable
$iscc = "$PSScriptRoot\vendor\inno\ISCC.exe"
if (-not (Test-Path $iscc)) {
    Get-Pinned 'https://github.com/jrsoftware/issrc/releases/download/is-7_1_1/innosetup-7.1.1-x64.exe' `
        '8a5a6711c3766a6e5fb74f280ba0e3551e719ce94538d901fdbd1f8f9920b3f0' vendor\innosetup.exe
    Start-Process vendor\innosetup.exe -Wait -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES',
        '/PORTABLE=1', '/CURRENTUSER', "/DIR=`"$PSScriptRoot\vendor\inno`""
}
& $iscc /Qp "/DVersion=$version" "/DAppDir=$app" "/O$PSScriptRoot\dist" installer.iss
Assert-Exit 'Inno Setup'

Get-ChildItem dist -File | ForEach-Object {
    "$((Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower())  $($_.Name)"
} | Out-File "$WorkDir\sums.txt" -Encoding ascii
Move-Item "$WorkDir\sums.txt" dist\SHA256SUMS.txt
Get-ChildItem dist | Select-Object Name, @{n = 'MB'; e = { [math]::Round($_.Length / 1MB, 1) } } | Out-String
