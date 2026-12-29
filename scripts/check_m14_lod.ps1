[CmdletBinding()]
param(
    [string]$BuildDir = "$PSScriptRoot\..\.runtime\m14\lod",
    [switch]$Paced,
    [switch]$SkipBuild
)
$ErrorActionPreference = 'Stop'
if (!$SkipBuild) {
    & "$PSScriptRoot\build_game.ps1" -Headless -Modules npc -BuildDir $BuildDir -Target m14_lod_test -Jobs 2
}
$exe = Join-Path $BuildDir 'm14_lod_test.exe'
$run = New-Item -ItemType Directory -Path (Join-Path $BuildDir ([guid]::NewGuid().ToString('N')))
$files = @($exe,"$PSScriptRoot\..\game\npc\lod.cpp","$PSScriptRoot\..\game\npc\lod.hpp","$PSScriptRoot\..\game\src\fixed_rate.hpp","$PSScriptRoot\..\tests\test_m14_lod.cpp")
[ordered]@{
    cpu = (Get-CimInstance Win32_Processor).Name
    ram_bytes = (Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory
    os = [Environment]::OSVersion.Version.ToString()
    display = (Get-CimInstance Win32_VideoController).Name
    files = Get-FileHash -LiteralPath $files | Select-Object Path,Hash
    paced = $Paced.IsPresent
    scope = 'native LOD scheduler only'
} | ConvertTo-Json -Depth 5 | Set-Content (Join-Path $run 'host.json') -Encoding utf8
Write-Output $run.FullName
$summary = Join-Path $run 'summary.jsonl'
& $exe (Join-Path $run 'compare.jsonl') compare | Tee-Object -FilePath $summary
if ($LASTEXITCODE) { throw 'Resident and reconstructed LOD results differ' }
& $exe (Join-Path $run 'a04.jsonl') | Tee-Object -FilePath $summary -Append
if ($LASTEXITCODE) { throw 'A04 failed' }
$warm = if ($Paced) {1800} else {60}
$samples = if ($Paced) {7200} else {240}
foreach ($n in 1,4) {
    foreach ($round in 1..3) {
        $csv = Join-Path $run "a06-$n-$round.csv"
        & $exe $csv $n $warm $samples ([int]$Paced.IsPresent) | Tee-Object -FilePath $summary -Append
        if ($LASTEXITCODE) { throw "A06 failed in round $round, worlds=$n" }
    }
}
