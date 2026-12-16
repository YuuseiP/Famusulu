# FamuGesture launcher: puts UE4SS and the mod into the Steam copy of the game, backs up the saves, starts the
# game and runs the hand tracker. Runs in Windows PowerShell 5.1 (this file must stay UTF-8 with BOM for that).
#   -CheckOnly        report what was found and change nothing
#   -Uninstall        take the mod out again (and UE4SS, if this script put it there)
#   -NoLaunch         install only
#   -GameDir <dir>    the game folder, when it is not found automatically
#   -SteamDir <dir>   look only in this Steam installation
# Anything else goes to the tracker, e.g. --camera 1
#
# UE4SS that this script installs is listed with hashes in ue4ss\famugesture-files.txt. Without that list, or when
# the DLLs were replaced since, UE4SS belongs to the player: only Mods\FamuGesture and its line in mods.txt are ours.
[CmdletBinding(PositionalBinding = $false)]
param([switch]$CheckOnly, [switch]$Uninstall, [switch]$NoLaunch, [string]$GameDir, [string]$SteamDir,
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$TrackerArgs)
$ErrorActionPreference = 'Stop'
. ([IO.Path]::Combine($PSScriptRoot, 'steam.ps1'))
trap { Write-Host "出错了：$($_.Exception.Message)" -ForegroundColor Red; exit 1 }

$ModName = 'FamuGesture'
$Payload = [IO.Path]::Combine($PSScriptRoot, 'ue4ss-payload')
$Parent = Split-Path -Parent $PSScriptRoot
$TrackerExe = [IO.Path]::Combine($PSScriptRoot, 'tracker\FamuGestureTracker.exe')
$DataDir = [IO.Path]::Combine($env:LOCALAPPDATA, 'FamuGesture')
$Packaged = [IO.File]::Exists($TrackerExe)  # release package; otherwise the source tree
if ($Packaged) {
    $ModSrc = [IO.Path]::Combine($PSScriptRoot, 'mods', $ModName)
    $BackupRoot = [IO.Path]::Combine($DataDir, 'backup')
} else {
    $ModSrc = [IO.Path]::Combine($Parent, 'mods', $ModName)
    $BackupRoot = [IO.Path]::Combine($Parent, 'backup')
}
$ModsTxt = 'ue4ss/Mods/mods.txt'

function Stop-With([string]$Message, [int]$Code) {
    Write-Host $Message -ForegroundColor Yellow
    exit $Code
}

function Get-Hash([string]$Path) {
    if (-not [IO.File]::Exists($Path)) { return '' }
    $sha = [Security.Cryptography.SHA256]::Create()
    $stream = [IO.File]::Open($Path, 'Open', 'Read', 'ReadWrite')
    try { return [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '').ToLower() }
    finally { $stream.Dispose(); $sha.Dispose() }
}

# Copy next to the target first, so an interrupted copy never leaves half a file under the real name.
function Copy-File([string]$From, [string]$To) {
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($To))
    [IO.File]::Copy($From, "$To.new", $true)
    [IO.File]::Delete($To)
    [IO.File]::Move("$To.new", $To)
}

# mods.txt is edited byte for byte (Latin-1 maps every byte to one character), so other lines stay untouched.
$Latin1 = [Text.Encoding]::GetEncoding(28591)
function Read-Raw([string]$Path) { [IO.File]::ReadAllText($Path, $Latin1) }
function Write-Raw([string]$Path, [string]$Text) { [IO.File]::WriteAllBytes($Path, $Latin1.GetBytes($Text)) }

function Get-ModEntries([string]$Text) {
    [regex]::Matches($Text, '(?m)^[ \t]*([^;:\r\n]+?)[ \t]*:[ \t]*(\d+)') |
        ForEach-Object { [pscustomobject]@{ Name = $_.Groups[1].Value; Value = $_.Groups[2].Value } }
}

function Add-ModEntry([string]$Text, [string]$Name, [string]$Value = '1') {
    $m = [regex]::Match($Text, "(?im)^[ \t]*$([regex]::Escape($Name))[ \t]*:[ \t]*(\d+)")
    if ($m.Success) {
        $g = $m.Groups[1]
        return $Text.Remove($g.Index, $g.Length).Insert($g.Index, $Value)
    }
    $eol = "`n"
    if ($Text.Contains("`r`n")) { $eol = "`r`n" }
    $keybinds = [regex]::Match($Text, '(?im)^[ \t]*(;[^\r\n]*keybinds|Keybinds[ \t]*:)')  # has to stay last
    if ($keybinds.Success) { return $Text.Insert($keybinds.Index, "$Name : $Value$eol") }
    if ($Text -and -not $Text.EndsWith("`n")) { return "$Text$eol$Name : $Value" }
    return "$Text$Name : $Value$eol"
}

function Remove-ModEntry([string]$Text, [string]$Name) {
    $m = [regex]::Match($Text, "(?im)^[ \t]*$([regex]::Escape($Name))[ \t]*:[^\r\n]*(\r?\n|\z)")
    if (-not $m.Success) { return $Text }
    $Text = $Text.Remove($m.Index, $m.Length)
    if (-not $m.Groups[1].Length) { $Text = [regex]::Replace($Text, '\r?\n\z', '') }
    return $Text
}

function Get-PayloadFiles {
    foreach ($f in [IO.Directory]::GetFiles($Payload, '*', 'AllDirectories')) {
        $f.Substring($Payload.Length + 1).Replace('\', '/')
    }
}

# State: none = no UE4SS; ours = installed by this script; player = the player's own
function Get-Ue4ss([string]$Bin) {
    $root = [IO.Path]::Combine($Bin, 'ue4ss')
    $list = [IO.Path]::Combine($root, 'famugesture-files.txt')
    $owned = @{}  # path -> hashes (two per file while an update is being copied)
    if ([IO.File]::Exists($list)) {
        foreach ($line in [IO.File]::ReadAllLines($list)) {
            if ($line -match '^([0-9a-f]{64})  (.+)$') { $owned[$Matches[2]] = @($owned[$Matches[2]]) + $Matches[1] }
        }
    }
    $dll = [IO.File]::Exists([IO.Path]::Combine($root, 'UE4SS.dll'))
    if ($owned.Count) {
        $state = 'ours'
        foreach ($f in 'dwmapi.dll', 'ue4ss/UE4SS.dll') {
            $hash = Get-Hash ([IO.Path]::Combine($Bin, $f))
            if ($hash -and $owned[$f] -notcontains $hash) { $state = 'player' }
        }
        if ($state -eq 'player' -and -not $dll) { $state = 'none' }
    } elseif ($dll) {
        $state = 'player'
    } elseif ([IO.File]::Exists([IO.Path]::Combine($Bin, 'UE4SS.dll'))) {  # layout of older UE4SS versions
        $state = 'player'; $root = $Bin
    } else { $state = 'none' }
    [pscustomobject]@{ State = $state; Root = $root; Mods = [IO.Path]::Combine($root, 'Mods'); List = $list; Owned = $owned }
}

# What has to be copied so that our UE4SS is complete. Files the player changed are left alone.
function Get-Ue4ssPlan([string]$Bin, $Ue4ss) {
    $copy = @(); $new = @{}
    $files = @(Get-PayloadFiles)
    foreach ($f in $Ue4ss.Owned.Keys) { if ($files -notcontains $f) { $new[$f] = $Ue4ss.Owned[$f] } }  # no longer shipped
    foreach ($f in $files) {
        if ($f -eq $ModsTxt) { continue }
        $want = Get-Hash ([IO.Path]::Combine($Payload, $f))
        $have = Get-Hash ([IO.Path]::Combine($Bin, $f))
        if ($have -and $have -ne $want -and $Ue4ss.Owned[$f] -notcontains $have) {
            if ($f -eq 'dwmapi.dll') { Stop-With "游戏文件夹里已经有别的程序放的 dwmapi.dll，没有覆盖它：$Bin`n请先移走那个文件，再运行一次。" 5 }
            continue
        }
        $new[$f] = $want
        if ($have -ne $want) { $copy += $f }
    }
    [pscustomobject]@{ Copy = $copy; New = $new }
}

function Write-OwnedList([string]$Path, $Lists) {
    $lines = @('# UE4SS files installed by FamuGesture. Its uninstaller removes exactly these; do not edit.')
    foreach ($l in $Lists) { foreach ($f in $l.Keys) { foreach ($h in $l[$f]) { if ($h) { $lines += "$h  $f" } } } }
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($Path))
    [IO.File]::WriteAllLines($Path, [string[]]($lines | Select-Object -Unique))
}

function Install-Ue4ss([string]$Bin, $Ue4ss, $Plan) {
    Write-OwnedList $Ue4ss.List @($Ue4ss.Owned, $Plan.New)
    foreach ($f in $Plan.Copy) { Copy-File ([IO.Path]::Combine($Payload, $f)) ([IO.Path]::Combine($Bin, $f)) }
    $txt = [IO.Path]::Combine($Bin, $ModsTxt)
    $source = [IO.Path]::Combine($Payload, $ModsTxt)
    if (-not [IO.File]::Exists($txt)) { Copy-File $source $txt }
    elseif ($Ue4ss.State -eq 'none') {  # left over from an earlier UE4SS: keep the player's own mods enabled
        $text = Read-Raw $source
        $known = @(Get-ModEntries $text | ForEach-Object { $_.Name })
        foreach ($e in Get-ModEntries (Read-Raw $txt)) {
            if ($known -notcontains $e.Name) { $text = Add-ModEntry $text $e.Name $e.Value }
        }
        Write-Raw $txt $text
    }
    Write-OwnedList $Ue4ss.List @($Plan.New)
    foreach ($f in $Plan.Copy) {
        if (-not [IO.File]::Exists([IO.Path]::Combine($Bin, $f))) {
            Stop-With "刚复制过去的 $f 不见了，多半是被安全软件隔离了。请在安全软件里恢复它并加入信任，再运行一次。" 6
        }
    }
}

# An own UE4SS may keep its mods elsewhere; guessing where would put the mod in the wrong place.
function Assert-DefaultModsFolder($Ue4ss) {
    $ini = [IO.Path]::Combine($Ue4ss.Root, 'UE4SS-settings.ini')
    if ([IO.File]::Exists($ini) -and [regex]::IsMatch((Read-Raw $ini), '(?im)^[ \t]*(ModsFolderPath|ControllingModsTxt)[ \t]*=[ \t]*[^\s;]')) {
        Stop-With "你的 UE4SS 设置里改过 mod 文件夹的位置（$ini），没有自动安装。`n请手动把 $ModSrc 复制到你的 mod 文件夹，并在 mods.txt 里加一行 $ModName : 1。" 7
    }
}

function Test-ModCurrent($Ue4ss) {
    $dst = [IO.Path]::Combine($Ue4ss.Mods, $ModName)
    foreach ($f in [IO.Directory]::GetFiles($ModSrc, '*', 'AllDirectories')) {
        if ((Get-Hash $f) -ne (Get-Hash ([IO.Path]::Combine($dst, $f.Substring($ModSrc.Length + 1))))) { return $false }
    }
    $txt = [IO.Path]::Combine($Ue4ss.Mods, 'mods.txt')
    if (-not [IO.File]::Exists($txt)) { return [IO.File]::Exists([IO.Path]::Combine($dst, 'enabled.txt')) }
    return [bool](Get-ModEntries (Read-Raw $txt) | Where-Object { $_.Name -eq $ModName -and $_.Value -ne '0' })
}

function Install-Mod($Ue4ss) {
    $dst = [IO.Path]::Combine($Ue4ss.Mods, $ModName)
    foreach ($f in [IO.Directory]::GetFiles($ModSrc, '*', 'AllDirectories')) {
        Copy-File $f ([IO.Path]::Combine($dst, $f.Substring($ModSrc.Length + 1)))
    }
    $txt = [IO.Path]::Combine($Ue4ss.Mods, 'mods.txt')
    if ([IO.File]::Exists($txt)) { Write-Raw $txt (Add-ModEntry (Read-Raw $txt) $ModName) }
    else { [IO.File]::WriteAllText([IO.Path]::Combine($dst, 'enabled.txt'), '') }  # UE4SS starts such a mod by itself
}

function Uninstall-All([string]$Bin, $Ue4ss) {
    $dst = [IO.Path]::Combine($Ue4ss.Mods, $ModName)
    if ([IO.Directory]::Exists($dst)) { [IO.Directory]::Delete($dst, $true) }
    $txt = [IO.Path]::Combine($Ue4ss.Mods, 'mods.txt')
    if ([IO.File]::Exists($txt)) {
        $before = Read-Raw $txt
        $text = Remove-ModEntry $before $ModName
        if ($Ue4ss.State -eq 'ours') {
            foreach ($e in Get-ModEntries (Read-Raw ([IO.Path]::Combine($Payload, $ModsTxt)))) { $text = Remove-ModEntry $text $e.Name }
        }
        if ($Ue4ss.State -eq 'ours' -and -not (Get-ModEntries $text)) { [IO.File]::Delete($txt) }
        elseif ($text -cne $before) { Write-Raw $txt $text }
    }
    if ($Ue4ss.State -eq 'ours') {
        foreach ($f in $Ue4ss.Owned.Keys) {
            $path = [IO.Path]::Combine($Bin, $f)
            if ($Ue4ss.Owned[$f] -contains (Get-Hash $path)) { [IO.File]::Delete($path) }
        }
        [IO.File]::Delete([IO.Path]::Combine($Ue4ss.Root, 'UE4SS.log'))
    }
    if ([IO.File]::Exists($Ue4ss.List)) { [IO.File]::Delete($Ue4ss.List) }
    if ($Ue4ss.State -ne 'ours') {
        Write-Host '已移除 FamuGesture。UE4SS 是你自己装的，连同其他 mod 和设置都保持原样。'
        return
    }
    $kept = @()
    if ([IO.Directory]::Exists($Ue4ss.Root)) {
        $dirs = @([IO.Directory]::GetDirectories($Ue4ss.Root, '*', 'AllDirectories') | Sort-Object Length -Descending) + $Ue4ss.Root
        foreach ($d in $dirs) { if (-not [IO.Directory]::GetFileSystemEntries($d).Length) { [IO.Directory]::Delete($d) } }
        if ([IO.Directory]::Exists($Ue4ss.Root)) { $kept = [IO.Directory]::GetFiles($Ue4ss.Root, '*', 'AllDirectories') }
    }
    Write-Host '已移除 FamuGesture 和它带来的 UE4SS。'
    if ($kept.Length) {
        Write-Host "下面这些是你后来加的或改过的，没有删（没有 UE4SS 时它们不会生效，重新装 UE4SS 后可以继续用）："
        $kept | ForEach-Object { Write-Host "  $_" }
    }
}

function Backup-Saves {
    $saves = [IO.Path]::Combine($env:USERPROFILE, "AppData\LocalLow\AllianceArts\$GameName")
    if (-not [IO.Directory]::Exists($saves)) { return }
    $files = [IO.Directory]::GetFiles($saves, '*.sav')
    if (-not $files.Length) { return }
    if ([IO.Directory]::Exists($BackupRoot)) {
        $last = [IO.Directory]::GetDirectories($BackupRoot, 'saves-*') | Sort-Object | Select-Object -Last 1
        if ($last -and -not ($files | Where-Object { (Get-Hash $_) -ne (Get-Hash ([IO.Path]::Combine($last, [IO.Path]::GetFileName($_)))) })) {
            Write-Host "存档和上次备份时一样：$last"
            return
        }
    }
    $dst = [IO.Path]::Combine($BackupRoot, ('saves-{0:yyyyMMdd-HHmmss}' -f (Get-Date)))
    foreach ($f in $files) { Copy-File $f ([IO.Path]::Combine($dst, [IO.Path]::GetFileName($f))) }
    Write-Host "存档已备份到 $dst"
}

# -- main ---------------------------------------------------------------------------------------------------------
$bin = if ($GameDir) { Resolve-GameBin $GameDir } else { Find-GameBin $SteamDir }
if (-not $bin) {
    if ($GameDir) { Stop-With "这个文件夹里没有找到游戏：$GameDir" 2 }
    Stop-With ("没有找到游戏。请先在 Steam 里安装《PUKEY GODDESS SHOT TRICK》，装完再运行一次。`n" +
        '已经装了的话，告诉我它在哪（在 Steam 里右键游戏 → 管理 → 浏览本地文件，复制地址栏）：start.cmd -GameDir "游戏文件夹"') 2
}
Write-Host "游戏位置：$bin"

function Get-GameProcess {
    Get-Process $GameProcess -ErrorAction SilentlyContinue | Where-Object { -not $_.Path -or $_.Path -eq "$bin\$GameProcess.exe" }
}
$running = [bool](Get-GameProcess)
$ue4ss = Get-Ue4ss $bin

if ($Uninstall) {
    if ($running) { Stop-With '请先退出游戏，再运行一次。' 3 }
    if ($ue4ss.State -eq 'none') { Write-Host '游戏里没有安装 UE4SS 和 FamuGesture，不用卸载。'; exit 0 }
    Uninstall-All $bin $ue4ss
    if ($Packaged -and [IO.Directory]::Exists($DataDir)) { Write-Host "存档备份和日志还留在 $DataDir，不需要的话可以自己删掉。" }
    exit 0
}

$plan = $null
if ($ue4ss.State -ne 'player') { $plan = Get-Ue4ssPlan $bin $ue4ss } else { Assert-DefaultModsFolder $ue4ss }
$ue4ssReady = -not $plan -or ($ue4ss.State -eq 'ours' -and -not $plan.Copy.Length)
$modReady = $ue4ssReady -and (Test-ModCurrent $ue4ss)

if ($CheckOnly) {
    $names = @{ none = '没有安装'; ours = '由 FamuGesture 安装'; player = '你自己装的（只会加入和移除 FamuGesture）' }
    Write-Host "游戏运行中：$running`nUE4SS：$($names[$ue4ss.State])`nmod 已安装且是最新：$modReady"
    exit 0
}

if ($running -and -not $modReady) { Stop-With '需要安装或更新 mod，请先退出游戏，再运行一次。' 3 }
if (-not $ue4ssReady) {
    Install-Ue4ss $bin $ue4ss $plan
    Write-Host '已安装 UE4SS（mod 加载器）。'
}
if (-not $modReady) {
    Install-Mod $ue4ss
    Write-Host '已安装 FamuGesture mod。'
}
Backup-Saves
if ($NoLaunch) { exit 0 }

if (-not $Packaged) {
    $python = [IO.Path]::Combine($Parent, 'gesture\.venv\Scripts\python.exe')
    if (-not [IO.File]::Exists($python)) { Stop-With "没有找到 $python，请先按 README 建好 gesture\.venv。" 8 }
}
if (-not $running) {
    Write-Host '正在通过 Steam 启动游戏……'
    Start-Process "steam://rungameid/$AppId"
    $deadline = (Get-Date).AddMinutes(5)
    while (-not (Get-GameProcess)) {
        if ((Get-Date) -gt $deadline) { Stop-With '等了 5 分钟游戏还没启动，请检查 Steam，再运行一次。' 4 }
        Start-Sleep -Seconds 2
    }
}

Write-Host '手势识别启动中，这个窗口请留着，退出游戏后它会自动结束。' -ForegroundColor Green
Write-Host 'Ctrl+Alt+P 暂停 / 恢复    Ctrl+Alt+R 开始 / 停止录制    Ctrl+Alt+X 退出识别' -ForegroundColor Green
$ErrorActionPreference = 'Continue'
if ($Packaged) {
    & $TrackerExe --exit-with-game --config ([IO.Path]::Combine($Parent, 'famugesture.yaml')) @TrackerArgs
} else {
    Set-Location -LiteralPath ([IO.Path]::Combine($Parent, 'gesture'))
    & $python -m famu_gesture --exit-with-game @TrackerArgs
}
$code = $LASTEXITCODE
if ($code) {
    Write-Host "手势识别意外结束了（代码 $code）。日志在 $DataDir\tracker.log" -ForegroundColor Yellow
    Write-Host '上面如果有 cannot open camera，说明摄像头没接好、被别的程序占用，或者 Windows 没有允许桌面应用使用相机。' -ForegroundColor Yellow
}
exit $code
