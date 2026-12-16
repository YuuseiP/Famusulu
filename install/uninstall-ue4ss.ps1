# Dev: removes UE4SS from the game completely, with every mod in it, whoever installed it.
# Players use uninstall.cmd of the release package, which keeps their own UE4SS and mods.
param([string]$GameDir, [switch]$Force)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'steam.ps1')
$bin = if ($GameDir) { Resolve-GameBin $GameDir } else { Find-GameBin }
if (-not $bin) { throw 'Game not found; pass -GameDir.' }
if (Get-Process -Name $GameProcess -ErrorAction SilentlyContinue) { throw 'Close the game first.' }
$targets = 'dwmapi.dll', 'ue4ss' | ForEach-Object { Join-Path $bin $_ } | Where-Object { Test-Path -LiteralPath $_ }
if (-not $targets) { Write-Host 'UE4SS is not installed.'; return }
if (-not $Force) {
    Write-Host "Would delete: $($targets -join ', ')"
    Get-ChildItem -LiteralPath (Join-Path $bin 'ue4ss\Mods') -Directory -ErrorAction SilentlyContinue | ForEach-Object { Write-Host "  mod: $($_.Name)" }
    Write-Host 'Run again with -Force to do it.'
    return
}
$targets | ForEach-Object { Remove-Item -LiteralPath $_ -Recurse -Force }
Write-Host 'UE4SS removed.'
