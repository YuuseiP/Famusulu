# Dev: copies UE4SS mods from this repo into the game and enables them in mods.txt.
#   tools\deploy.ps1                     FamuGesture
#   tools\deploy.ps1 -Mods FamuProbe     the research probe (runs %TEMP%\famuprobe_eval.lua: never give it to players)
param([string[]]$Mods = @('FamuGesture'), [string]$GameDir)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
. (Join-Path $Root 'install\steam.ps1')
$Mods = $Mods | ForEach-Object { $_ -split ',' } | Where-Object { $_ }
$bin = if ($GameDir) { Resolve-GameBin $GameDir } else { Find-GameBin }
if (-not $bin) { throw 'Game not found; pass -GameDir.' }
$ModsDir = Join-Path $bin 'ue4ss\Mods'
$ModsTxt = Join-Path $ModsDir 'mods.txt'
if (-not (Test-Path -LiteralPath $ModsTxt)) { throw "UE4SS is not installed in $bin; run start-test.cmd -NoLaunch first." }

foreach ($m in $Mods) {
    $src = Join-Path $Root "mods\$m"
    if (-not (Test-Path -LiteralPath $src)) { throw "No such mod: $src" }
    $dst = Join-Path $ModsDir $m
    if (Test-Path -LiteralPath $dst) { Remove-Item -LiteralPath $dst -Recurse -Force }
    Copy-Item -LiteralPath $src -Destination $dst -Recurse
    $lines = Get-Content -LiteralPath $ModsTxt
    if (-not ($lines | Where-Object { $_ -match "^\s*$([regex]::Escape($m))\s*:" })) {
        # Insert before the built-in Keybinds block, which must stay last.
        $idx = [Array]::FindIndex([string[]]$lines, [Predicate[string]]{ param($l) $l -match 'Built-in keybinds' })
        if ($idx -lt 0) { $idx = $lines.Count }
        $lines = @($lines | Select-Object -First $idx) + "$m : 1" + @($lines | Select-Object -Skip $idx)
        Set-Content -LiteralPath $ModsTxt -Value $lines
    }
    Write-Host "deployed $m"
}
