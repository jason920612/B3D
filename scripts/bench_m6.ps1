# Reproducible fixed-work ECS measurements. No Blender or Python required.
[CmdletBinding()]
param([ValidateRange(1,64)][int]$Jobs=4)
$ErrorActionPreference='Stop'
$base = [IO.Path]::GetFullPath("$PSScriptRoot\..\.runtime\m6")
$build = Join-Path $base 'bench-build'
& "$PSScriptRoot\build_m6.ps1" -BuildDir $build -Target m6_bench -Jobs $Jobs
$root = Join-Path $base ("bench-results\"+[guid]::NewGuid().ToString('N'))
$null = New-Item -Path $root -ItemType Directory
Write-Output "Results: $root"
$cpu = (Get-CimInstance Win32_Processor | Select-Object -First 1).Name.Trim()
$os = Get-CimInstance Win32_OperatingSystem
$files = Get-ChildItem -Path "$build\bench\m6_bench_*.exe" -File
$buildInfo = [ordered]@{
    started_utc=[DateTime]::UtcNow.ToString('o')
    cpu=$cpu; os="$($os.Caption) $($os.Version)"; ram_kib=$os.TotalVisibleMemorySize
    compiler=(Get-Command cl.exe).FileVersionInfo.FileVersion
    configuration='Release'; language='C++23'; fp='/fp:strict'
    artifacts=@($files | ForEach-Object {
        @{ name=$_.Name; sha256=(Get-FileHash -LiteralPath $_.FullName).Hash }
    })
}
$buildInfo | ConvertTo-Json -Depth 5 | Set-Content -Encoding UTF8 -LiteralPath "$root\environment.json"
$cases = foreach($gap in 10,30) {
    foreach($stride in 1,8) {
        foreach($grain in 32,256) {
            [pscustomobject]@{ interval=$gap; stride=$stride; grain=$grain }
        }
    }
}

# Rotate page order and the starting workload for each independent round.
$pages = @(32,64,128)
$digests = @{}
$rows = foreach ($round in 1..3) {
    for ($c=0; $c -lt $cases.Count; ++$c) {
        $case = $cases[($c+3*($round-1))%$cases.Count]
        for ($p=0; $p -lt $pages.Count; ++$p) {
            $page = $pages[($p+$round-1)%$pages.Count]
            $raw = & "$build\bench\m6_bench_$page.exe" $case.interval $case.stride $case.grain
            if ($LASTEXITCODE -ne 0) { throw "Benchmark failed for round $round / case $c / page $page" }
            $raw | Set-Content -Encoding UTF8 -LiteralPath "$root\case-$round-$c-$page.json"
            $sample = $raw | ConvertFrom-Json
            if ($sample.count -ne 240 -or $sample.samples_ns.Count -ne $sample.count -or
                $sample.waits_ns.Count -ne $sample.count -or $sample.page -ne $page) {
                throw 'Incomplete measurement or wrong executable'
            }
            $key = [string]$case.stride
            if ($digests.ContainsKey($key) -and $digests[$key] -ne $sample.digest) { throw 'State divergence' }
            $digests[$key] = $sample.digest
            $sample | Add-Member -MemberType NoteProperty -Name round -Value $round
            $sample | Select-Object -Property * -ExcludeProperty samples_ns,waits_ns
        }
    }
}
if ($rows.Count -ne 72) { throw 'Incomplete run' }
$csvOptions = @{}
if ($PSVersionTable.PSVersion.Major -lt 6) { $csvOptions.NoTypeInformation = $true }
$rows | Export-Csv @csvOptions -Encoding UTF8 -LiteralPath "$root\report.csv"
Write-Output "Completed $($rows.Count) independent runs, all per-stride digests agree."
