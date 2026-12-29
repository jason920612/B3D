# Replay the same requests through either the native client or B3D.
[CmdletBinding()]
param([switch]$UseB3D)
$ErrorActionPreference = 'Stop'
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$repo = (Resolve-Path "$PSScriptRoot\..\..").Path
$game = Join-Path $repo '.runtime\m6\build\b3d-game.exe'
$cli = Join-Path $repo 'b3d.cmd'
$run = Join-Path $repo ('.runtime\m6\examples\' + [guid]::NewGuid().ToString('N'))
if (!(Test-Path -LiteralPath $game -PathType Leaf)) { throw 'Run scripts/build_m6.ps1 first.' }
if ($UseB3D) {
    $init = & $cli workspace init coast --path $run --json
    if ($LASTEXITCODE -ne 0) { throw "$init" }
}

function Invoke-CounterRequest([string]$Operation, [string[]]$Targets, $Parameters) {
    $message = @{
        protocol = '1.0'
        request_id = [guid]::NewGuid().ToString('N')
        operation = $Operation
        targets = $Targets
        parameters = $Parameters
        workspace = $run
        branch = 'main'
    } | ConvertTo-Json -Depth 12 -Compress
    if ($UseB3D) {
        $raw = $message | & $cli execute --stdin --json
    } else {
        $raw = $message | & $game --root $run
    }
    if ($LASTEXITCODE -ne 0) { throw "$Operation failed at $run. $raw" }
    $reply = $raw | ConvertFrom-Json
    if (!$reply.success -or $reply.result.items.Count -ne $Targets.Count) {
        throw "Unexpected $Operation reply at $run. $raw"
    }
    $reply.result.items
}

$start = Get-Content "$PSScriptRoot\create.json" -Raw -Encoding UTF8 | ConvertFrom-Json
$pair = Invoke-CounterRequest $start.operation $start.targets $start.parameters
$coast = ($pair | Where-Object target -eq 'coast').instance_id
$harbor = ($pair | Where-Object target -eq 'harbor').instance_id
$null = Invoke-CounterRequest game.runtime.step $coast @{ expected_tick = 0; ticks = 60 }
$save = Invoke-CounterRequest game.snapshot.save $coast @{ tick = 60 }
$change = @{ tick = 73; source = 'ai'; sequence = 1; target = 'counter'; add = 7 }
$original = Invoke-CounterRequest game.runtime.step $coast @{
    expected_tick = 60; ticks = 60; inputs = @($change)
}
$copy = Invoke-CounterRequest game.snapshot.restore $save.snapshot_id @{}
$fork = Invoke-CounterRequest game.runtime.step $copy.instance_id @{ expected_tick = 60; ticks = 60 }
$check = @{ instance_id = $coast; end_tick = 120; workers = 4 }
$exact = Invoke-CounterRequest game.replay.verify $save.snapshot_id $check
$check.compare_instance_id = $copy.instance_id
$comparison = Invoke-CounterRequest game.replay.verify $save.snapshot_id $check
$difference = $comparison.first_divergence
if ($original.counter -ne 127 -or $fork.counter -ne 120 -or !$exact.passed -or
    $comparison.passed -or $difference.tick -ne 73 -or $difference.field -ne 'counter' -or
    $difference.expected -ne 80 -or $difference.actual -ne 73) {
    throw "Replay mismatch at $run"
}

# Only the fork switches to the second DLL. Both timelines advance one tick.
$plan = Invoke-CounterRequest game.module.plan $copy.instance_id @{ candidate = 'counter.v2' }
$null = Invoke-CounterRequest game.module.apply $copy.instance_id @{ plan_id = $plan.plan_id }
$both = Invoke-CounterRequest game.runtime.step @($coast, $copy.instance_id) @{ expected_tick = 120; ticks = 1 }
$untouched = Invoke-CounterRequest game.runtime.inspect $harbor @{}
if (($both | Where-Object target -eq $coast).counter -ne 128 -or
    ($both | Where-Object target -eq $copy.instance_id).counter -ne 122 -or $untouched.tick -ne 0) {
    throw "Unexpected module or instance state at $run"
}
[ordered]@{
    workspace = $run
    use_b3d = [bool]$UseB3D
    snapshot_id = $save.snapshot_id
    original_id = $coast
    fork_id = $copy.instance_id
    untouched_id = $harbor
    untouched_tick = $untouched.tick
    replay_passed = $exact.passed
    first_divergence = $difference
    counters_at_120 = @($original.counter, $fork.counter)
    counters_at_121 = @(($both | Where-Object target -eq $coast).counter,
                        ($both | Where-Object target -eq $copy.instance_id).counter)
} | ConvertTo-Json -Depth 10
