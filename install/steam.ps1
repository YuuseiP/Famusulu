# Shared by the installer and the dev scripts: where is the Steam copy of the game?
# Works in Windows PowerShell 5.1 and PowerShell 7.
$AppId = 4150720
$GameName = 'PUKEY_GODDESS_SHOT_TRICK'
$GameProcess = "$GameName-Win64-Shipping"

# Started from PowerShell 7, Windows PowerShell inherits the module path of 7 and loads the wrong modules.
$env:PSModulePath = (Join-Path $PSHOME 'Modules') + ';' + $env:PSModulePath

# Any folder of the game (or the Steam library that holds it) -> its Binaries\Win64 folder.
function Resolve-GameBin([string]$Dir) {
    $Dir = $Dir.Trim().Trim('"').TrimEnd('\')
    if (-not $Dir) { return }
    foreach ($sub in '', 'Binaries\Win64', "$GameName\Binaries\Win64", "$GameName\$GameName\Binaries\Win64",
        "steamapps\common\$GameName\$GameName\Binaries\Win64") {
        $bin = [IO.Path]::Combine($Dir, $sub)
        if ([IO.File]::Exists([IO.Path]::Combine($bin, "$GameProcess.exe"))) { return $bin }
    }
}

# $SteamDir: look only in this Steam installation. Default: every Steam installation Windows knows about.
function Find-GameBin([string]$SteamDir) {
    $steam = @($SteamDir)
    if (-not $SteamDir) {
        $steam = @(
            (Get-ItemProperty 'HKCU:\Software\Valve\Steam' -ErrorAction SilentlyContinue).SteamPath
            (Get-ItemProperty 'HKLM:\SOFTWARE\WOW6432Node\Valve\Steam' -ErrorAction SilentlyContinue).InstallPath
            Get-Process steam -ErrorAction SilentlyContinue | Where-Object { $_.Path } | ForEach-Object { Split-Path $_.Path }
        ) | Where-Object { $_ } | ForEach-Object { $_.Replace('/', '\') } | Select-Object -Unique
    }
    foreach ($s in $steam) {
        $libs = @($s)
        $vdf = [IO.Path]::Combine($s, 'steamapps\libraryfolders.vdf')
        if ([IO.File]::Exists($vdf)) {
            $text = [IO.File]::ReadAllText($vdf)  # UTF-8
            $libs += [regex]::Matches($text, '"path"\s+"([^"]+)"') | ForEach-Object { $_.Groups[1].Value.Replace('\\', '\') }
        }
        foreach ($l in $libs) {
            $bin = Resolve-GameBin $l
            if ($bin) { return $bin }
        }
    }
}
