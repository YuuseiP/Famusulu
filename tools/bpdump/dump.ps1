# Dump cooked Blueprint packages to JSON *with* Kismet bytecode (CUE4Parse.CLI cannot: it never sets ReadScriptData).
# Needs PowerShell 7.6+ (.NET 10). lib\ holds CUE4Parse 1.2.2.202612 and its NuGet dependencies, plus the
# oodle-data-shared.dll / zlib-ng2.dll shipped with tools\cue4parse.
#
#   pwsh -NoProfile -File tools\bpdump\dump.ps1 -OutDir <dir> -Packages "Art/UI/Choice/WB_Choise,Art/UI/PlayerAnimation/WB_PlayerAnimation"
#   python -I tools\bpdump\kdis.py <dir>\WB_Choise.json > WB_Choise.txt      # readable pseudo-code
#
# Package paths are relative to /Game/Bacchus/ (no extension). Read-only: the game files are never written.
param(
    [Parameter(Mandatory)][string]$OutDir,
    [Parameter(Mandatory)][string]$Packages,
    [string]$GameDir,   # default: the Steam copy
    [string]$Usmap = (Join-Path $PSScriptRoot '..\cue4parse\PUKEY.usmap')
)
$ErrorActionPreference = 'Stop'
$LibDir = Join-Path $PSScriptRoot 'lib'
. (Join-Path $PSScriptRoot '..\..\install\steam.ps1')
$bin = if ($GameDir) { Resolve-GameBin $GameDir } else { Find-GameBin }
if (-not $bin) { throw 'Game not found; pass -GameDir.' }
$GameDir = (Get-Item -LiteralPath $bin).Parent.Parent.Parent.FullName

# Resolve CUE4Parse's dependencies from lib\ (a C# handler: a PowerShell script block here recurses forever).
Add-Type -TypeDefinition @"
using System; using System.IO; using System.Reflection;
public static class BpDumpResolver {
  static string dir;
  public static void Register(string d){ dir=d; AppDomain.CurrentDomain.AssemblyResolve += (s,e)=>{ var n=new AssemblyName(e.Name).Name; if(n.EndsWith(".resources")) return null; var p=Path.Combine(dir,n+".dll"); return File.Exists(p)?Assembly.LoadFrom(p):null; }; }
}
"@
[BpDumpResolver]::Register($LibDir)
$null = [System.Reflection.Assembly]::LoadFrom((Join-Path $LibDir 'CUE4Parse.dll'))
$refs = @((Join-Path $LibDir 'CUE4Parse.dll'), (Join-Path $LibDir 'GenericReader.dll'), (Join-Path $LibDir 'Oodle.NET.dll'),
    [Newtonsoft.Json.JsonConvert].Assembly.Location)
Add-Type -IgnoreWarnings -WarningAction SilentlyContinue -ReferencedAssemblies $refs -TypeDefinition @"
using System; using System.IO;
using CUE4Parse.FileProvider; using CUE4Parse.UE4.Versions; using CUE4Parse.MappingsProvider.Usmap; using CUE4Parse.Compression;
using Newtonsoft.Json;
public static class BpDumper {
  static DefaultFileProvider p;
  public static string Init(string gameDir, string usmap, string oodle){
    OodleHelper.Initialize(oodle);
    p = new DefaultFileProvider(gameDir, SearchOption.AllDirectories, new VersionContainer(EGame.GAME_UE5_LATEST), StringComparer.OrdinalIgnoreCase);
    p.MappingsContainer = new FileUsmapTypeMappingsProvider(usmap);
    p.ReadScriptData = true;   // keep UStruct.ScriptBytecode
    p.Initialize();
    var n = p.Mount();
    p.PostMount();
    return "mounted " + n + " containers, " + p.Files.Count + " files";
  }
  public static string Dump(string path, string outFile){
    var ex = p.LoadPackage(path).GetExports();
    Directory.CreateDirectory(Path.GetDirectoryName(outFile));
    File.WriteAllText(outFile, JsonConvert.SerializeObject(ex, Formatting.Indented));
    return path + " -> " + outFile;
  }
}
"@
[BpDumper]::Init($GameDir, (Resolve-Path $Usmap).Path, (Join-Path $LibDir 'oodle-data-shared.dll'))
foreach ($pk in $Packages.Split(',')) {
    $pk = $pk.Trim()
    if (-not $pk) { continue }
    $name = [System.IO.Path]::GetFileName($pk)
    try { [BpDumper]::Dump("PUKEY_GODDESS_SHOT_TRICK/Content/Bacchus/$pk.uasset", (Join-Path $OutDir "$name.json")) }
    catch { "FAIL $pk : $($_.Exception.InnerException ?? $_.Exception)" }
}
