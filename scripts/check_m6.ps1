# Run from PowerShell. Python 3.11+ drives the independent CLI acceptance cases only.
[CmdletBinding()]
param(
    [switch]$SkipBuild,
    [string]$BuildDir = "$PSScriptRoot\..\.runtime\m6\build",
    [string]$Python = 'python'
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$BuildDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($BuildDir)
$run = [DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N')
$out = (New-Item -ItemType Directory -Path "$PSScriptRoot\..\.runtime\m6\evidence\$run" -Force).FullName
$utf8 = [Text.UTF8Encoding]::new($false)
$summary = [ordered]@{
    run = $run
    started_utc = [DateTime]::UtcNow.ToString('o')
    passed = $false
    scope = 'Local Windows host. A01 uses isolated files and a minimal PATH. No clean machine or physical GPU removal was tested.'
    build_dir = $BuildDir
    skip_build = [bool]$SkipBuild
    native_tests = [ordered]@{}
    cases = [ordered]@{}
}
Write-Output "M6 evidence: $out"
try {
    if (!$SkipBuild) {
        & "$PSScriptRoot\build_m6.ps1" -BuildDir $BuildDir | Tee-Object -FilePath "$out\build.log"
    }
    Copy-Item -LiteralPath "$BuildDir\build-manifest.json" -Destination $out
    $manifest = Get-Content -LiteralPath "$out\build-manifest.json" -Raw -Encoding UTF8 | ConvertFrom-Json
    $summary.artifacts = [ordered]@{}
    foreach ($artifact in $manifest.artifacts) {
        $hash = (Get-FileHash -LiteralPath (Join-Path $BuildDir $artifact.name) -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($artifact.sha256 -ne $hash) { throw "Build manifest mismatch: $($artifact.name)" }
        $summary.artifacts[$artifact.name] = $hash
    }
    if (!$summary.artifacts['b3d-game.exe']) { throw 'Missing native executable in manifest' }

    # JUnit retains successful test stdout too. Use it instead of running the crash cases twice.
    & ctest --test-dir $BuildDir --no-tests=error --output-on-failure --test-output-size-passed 1048576 --test-output-size-failed 1048576 --output-junit "$out\ctest.xml" |
        Tee-Object -FilePath "$out\ctest.log"
    $summary.ctest_exit = $LASTEXITCODE
    [xml]$suite = Get-Content -LiteralPath "$out\ctest.xml" -Raw -Encoding UTF8
    foreach ($test in $suite.testsuite.testcase) {
        $summary.native_tests[$test.name] = $test.status
    }
    $native = [ordered]@{
        'M06-A05' = @('ecs_test', 'graph_test')
        'M06-A06' = @('codec_test', 'store_test')
        'M06-A07' = @('modules_test', 'modules_restart_test')
        'M06-A08' = @('process_test')
    }
    foreach ($id in $native.Keys) {
        $row = [ordered]@{status = 'passed'; evidence = @()}
        foreach ($name in $native[$id]) {
            $test = $suite.testsuite.testcase | Where-Object name -EQ $name
            $file = "$id-$name.log"
            $raw = [string]$test.'system-out'
            [IO.File]::WriteAllText("$out\$file", $raw, $utf8)
            $row.evidence += $file
            if ($test.status -ne 'run' -or !$raw.Contains($id) -or $raw.Contains('exceeds the threshold') -or !$summary.artifacts["$name.exe"]) {
                $row.status = 'failed'
            }
        }
        $summary.cases[$id] = $row
        Write-Output "$id $($row.status)"
    }

    & $Python -X utf8 "$PSScriptRoot\verify_m6.py" --exe "$BuildDir\b3d-game.exe" --out "$out\cli" |
        Tee-Object -FilePath "$out\cli.log"
    $summary.cli_exit = $LASTEXITCODE
    $cli = Get-ChildItem -LiteralPath "$out\cli" -Directory -Filter 'm6-*'
    $report = Get-Content -LiteralPath "$($cli.FullName)\summary.json" -Raw -Encoding UTF8 | ConvertFrom-Json
    $summary.cli_evidence = "cli/$($cli.Name)/requests.jsonl"
    foreach ($id in 'M06-A01','M06-A02','M06-A03','M06-A04') {
        $summary.cases[$id] = $report.cases.$id
    }
    $failed = @($summary.cases.Keys | Where-Object { $summary.cases[$_].status -ne 'passed' })
    if ($failed.Count -or $summary.ctest_exit -or $summary.cli_exit -or !$report.passed) {
        throw "M6 gate failed. Cases: $failed CTest: $($summary.ctest_exit) CLI: $($summary.cli_exit)"
    }
    $summary.passed = $true
} catch {
    $summary.error = $_.Exception.Message
    throw
} finally {
    $summary.finished_utc = [DateTime]::UtcNow.ToString('o')
    [IO.File]::WriteAllText("$out\summary.json", ($summary | ConvertTo-Json -Depth 32), $utf8)
    Write-Output "M6 summary: $out\summary.json"
}
