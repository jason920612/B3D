[CmdletBinding()]
param(
    [string]$BuildDir = "$PSScriptRoot\..\.runtime\m14\city",
    [switch]$Paced,
    [switch]$SkipBuild
)
$ErrorActionPreference = 'Stop'
if (!$SkipBuild) {
    & "$PSScriptRoot\build_game.ps1" -Headless -Modules npc,physics,assets,play -BuildDir $BuildDir -Target m14_city_test -Jobs 2
}
$BuildDir = (Resolve-Path -LiteralPath $BuildDir).Path
$exe = Join-Path $BuildDir 'm14_city_test.exe'
$hash = (Get-FileHash -LiteralPath $exe).Hash
$run = New-Item -ItemType Directory -Path (Join-Path $BuildDir ([guid]::NewGuid().ToString('N')))
Write-Output $run.FullName
$warm = if ($Paced) {1800} else {0}
$samples = if ($Paced) {7200} else {2}
$rounds = if ($Paced) {3} else {1}
$boost = $env:B3D_CITY_TICK_BOOST -ceq '1'
$priorityCount = if ($boost) {6 * ($warm + $samples)} else {0}
$drive = $run.PSDrive.Name
$compiler = Get-Content -LiteralPath (Join-Path $BuildDir 'compile_commands.json') -Raw | ConvertFrom-Json |
    Where-Object { $_.command -like '*m14_city_test.dir*' -or $_.file -match '[/\\]npc[/\\]lod.cpp$' }
$files = @($exe,$PSCommandPath,"$PSScriptRoot\..\game\src\fixed_rate.hpp","$PSScriptRoot\..\game\src\batch_workers.hpp","$PSScriptRoot\..\game\play\npc_intent.hpp","$PSScriptRoot\..\game\physics\character.cpp","$PSScriptRoot\..\game\play\quest.cpp")
$files += @(Get-ChildItem "$PSScriptRoot\..\game\npc" -File | ForEach-Object FullName)
$files += @(Get-ChildItem "$PSScriptRoot\..\tests\test_m14_city*" -File | ForEach-Object FullName)
$machine = [ordered]@{
    os = Get-CimInstance Win32_OperatingSystem | Select-Object Caption,Version,BuildNumber,OSArchitecture
    cpu = @(Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors,MaxClockSpeed)
    ram_bytes = (Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory
    ram = @(Get-CimInstance Win32_PhysicalMemory | Select-Object Capacity,ConfiguredClockSpeed,Speed)
    gpu = @(Get-CimInstance Win32_VideoController | Select-Object Name,DriverVersion)
    graphics_requested = $false
    storage = Get-Partition -DriveLetter $drive | Get-Disk | Select-Object FriendlyName,BusType,Size
    free_bytes = (Get-PSDrive $drive).Free
    power = (powercfg.exe /getactivescheme | Out-String).Trim()
    timer_hz = [Diagnostics.Stopwatch]::Frequency
    powershell = $PSVersionTable.PSVersion.ToString()
    compiler = @($compiler | ForEach-Object command)
    modules = @(Get-Content (Join-Path $BuildDir 'b3d-modules.txt'))
    files = @(Get-FileHash -LiteralPath $files | Select-Object Path,Hash)
    paced = $Paced.IsPresent
    tick_boost = $boost
    warm_ticks = $warm
    measured_ticks = $samples
    rounds = $rounds
    workload = 'M14-A06'
    scope = if ($Paced) {'city'} else {'smoke'}
}
$machine | ConvertTo-Json -Depth 6 | Set-Content (Join-Path $run 'host.json') -Encoding utf8
function Write-CityProcessSnapshot([string]$Path) {
    Get-Process | Group-Object ProcessName | Select-Object Name,Count |
        ConvertTo-Json -Depth 3 | Set-Content -LiteralPath $Path -Encoding utf8
}
$failures = @()
foreach ($n in 1,4) {
    foreach ($round in 1..$rounds) {
        $prefix = Join-Path $run "city-$n-$round"
        if ((Get-FileHash -LiteralPath $exe).Hash -ne $hash) { throw 'City executable changed during measurement' }
        Write-CityProcessSnapshot "$prefix.before.json"
        $begin = [DateTime]::UtcNow
        $raw = & $exe "$prefix.csv" $n $warm $samples ([int]$Paced.IsPresent) 2> "$prefix.stderr.txt"
        $exit = $LASTEXITCODE
        $end = [DateTime]::UtcNow
        $raw | Set-Content "$prefix.stdout.json" -Encoding utf8
        Write-CityProcessSnapshot "$prefix.after.json"
        $row = $null
        try { $row = ($raw -join [Environment]::NewLine) | ConvertFrom-Json } catch { }
        $valid = $null -ne $row -and $row.threshold_met -is [bool] -and $exit -eq 0 -and
            $row.worlds -eq $n -and $row.warm_ticks -eq $warm -and $row.samples -eq $samples -and
            $row.worker_threads -eq 6 -and $row.tick_priority.enabled -eq $boost -and
            $row.tick_priority.raised -eq $priorityCount -and $row.tick_priority.restored -eq $priorityCount -and
            $row.tick_priority.failed -eq 0 -and $row.tick_priority.skipped -eq 0 -and
            $row.paced -eq $Paced.IsPresent -and $row.graphics_device_count -eq 0 -and
            ($row.population_per_world -join ',') -eq '100,900,9000' -and
            (Test-Path -LiteralPath "$prefix.csv") -and
            ([IO.File]::ReadLines("$prefix.csv") | Measure-Object).Count -eq (1+$warm+$samples)
        if ((Get-FileHash -LiteralPath $exe).Hash -ne $hash) { $valid = $false }
        if (!$valid -or ($Paced -and !$row.threshold_met)) { $failures += "$n/$round" }
        [ordered]@{
            worlds=$n; round=$round; begin_utc=$begin.ToString('o'); end_utc=$end.ToString('o')
            exit_code=$exit; valid=$valid; result=$row
        } | ConvertTo-Json -Depth 10 -Compress | Tee-Object -FilePath (Join-Path $run 'summary.jsonl') -Append
    }
}
if ($failures.Count) { throw "City benchmark failures (worlds/round): $($failures -join ', ')" }

