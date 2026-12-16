#requires -Version 7
# Builds dist\FamuGesture-demo-v<version>-win64.zip: start / uninstall entries, the packaged tracker, the mod and UE4SS.
# The version is VERSION in mods\FamuGesture\Scripts\main.lua. Needs uv; can be run again at any time.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$Root = Split-Path -Parent $PSScriptRoot
$Dist = Join-Path $Root 'dist'
$Build = Join-Path $Dist 'build'
$Gesture = Join-Path $Root 'gesture'

$version = [regex]::Match((Get-Content -Raw (Join-Path $Root 'mods\FamuGesture\Scripts\main.lua')), 'local VERSION = "([\d.]+)"').Groups[1].Value
if (-not $version) { throw 'VERSION not found in main.lua' }
$name = "FamuGesture-demo-v$version"
$out = Join-Path $Dist $name
$zip = Join-Path $Dist "$name-win64.zip"
foreach ($p in $out, $zip, "$zip.sha256", (Join-Path $Build 'work'), (Join-Path $Build 'app')) {
    if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Recurse -Force }
}

# 1. Tracker, built in its own environment (no test packages)
$env:UV_PROJECT_ENVIRONMENT = Join-Path $Build 'venv'
$env:UV_LINK_MODE = 'copy'
uv sync --project $Gesture --locked --no-dev --group build
$python = Join-Path $env:UV_PROJECT_ENVIRONMENT 'Scripts\python.exe'
& $python -m PyInstaller (Join-Path $Gesture 'famu_gesture\__main__.py') --name FamuGestureTracker --onedir --console --noupx `
    --noconfirm --clean --log-level WARN --paths $Gesture --add-data "$Gesture\models\hand_landmarker.task;models" `
    --collect-data mediapipe --collect-binaries mediapipe --exclude-module tkinter `
    --distpath (Join-Path $Build 'app') --workpath (Join-Path $Build 'work') --specpath $Build

# 2. Package folder
$app = New-Item -ItemType Directory -Force (Join-Path $out 'app')
Copy-Item (Join-Path $Root 'install\package\*') $out
Copy-Item (Join-Path $Root 'install\launch.ps1'), (Join-Path $Root 'install\steam.ps1'), (Join-Path $Gesture 'famugesture.example.yaml') $app
Copy-Item -Recurse (Join-Path $Root 'install\ue4ss-payload') $app
New-Item -ItemType Directory (Join-Path $app 'mods') | Out-Null
Copy-Item -Recurse (Join-Path $Root 'mods\FamuGesture') (Join-Path $app 'mods')
Copy-Item -Recurse (Join-Path $Build 'app\FamuGestureTracker') (Join-Path $app 'tracker')

# 3. Licences of what is packed into the tracker
$licenses = New-Item -ItemType Directory (Join-Path $app 'licenses')
$site = Join-Path $env:UV_PROJECT_ENVIRONMENT 'Lib\site-packages'
foreach ($d in Get-ChildItem $site -Directory -Filter '*.dist-info') {
    $files = Get-ChildItem $d -Recurse -File | Where-Object { $_.Name -match '^(LICEN[CS]E|COPYING|NOTICE|AUTHORS)' -or $_.Directory.Name -eq 'licenses' }
    if ($files) {
        $t = New-Item -ItemType Directory (Join-Path $licenses ($d.Name -replace '\.dist-info$'))
        $files | Copy-Item -Destination $t -Force
    }
}
$base = & $python -c 'import sys; print(sys.base_prefix)'
Get-ChildItem $base -File -Filter 'LICENSE*' | ForEach-Object { Copy-Item $_ (Join-Path $licenses 'python-LICENSE.txt') }

# 4. Nothing about the build machine may be inside
& $python (Join-Path $PSScriptRoot 'check_release.py') $out "Users\$env:USERNAME" "Users/$env:USERNAME" "Users\\$env:USERNAME" $env:COMPUTERNAME $Root $Root.Replace('\', '/') $Root.Replace('\', '\\')

# 5. Zip, checksum, release notes
[IO.Compression.ZipFile]::CreateFromDirectory($out, $zip, 'Optimal', $true)
$hash = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
"$hash  $(Split-Path -Leaf $zip)`n" | Set-Content -NoNewline "$zip.sha256"
$notes = [IO.File]::ReadAllText((Join-Path $Root 'install\release-notes.md'))
$notes = $notes.Replace('{zip}', (Split-Path -Leaf $zip)).Replace('{size}', [math]::Round((Get-Item $zip).Length / 1MB)).Replace('{sha256}', $hash)
[IO.File]::WriteAllText((Join-Path $Dist 'release-notes.md'), $notes)
'{0}  {1:N1} MB, unpacked {2:N1} MB' -f $zip, ((Get-Item $zip).Length / 1MB), ((Get-ChildItem $out -Recurse -File | Measure-Object Length -Sum).Sum / 1MB)
$hash
