# Windows PowerShell 5.1 or PowerShell 7. See docs/game/M20_HOST.md.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Packages,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string]$TrustedIndexSha256,
    [Parameter(Mandatory)][string]$OutputDirectory,
    [ValidateSet('both','server','player')][string]$Mode = 'both',
    [switch]$Graphics,
    [string]$Challenge
)
$ErrorActionPreference = 'Stop'
if ($PSBoundParameters.ContainsKey('Challenge') -and $Challenge -cnotmatch '^[a-f0-9]{64}\z') {
    throw 'Expected a 64-character lowercase hex challenge'
}
$challengeSuffix = if ($Challenge) { "-$Challenge" } else { '' }
if ($Graphics -and $Mode -eq 'server') { throw 'Graphics needs a player package' }
$Mode = $Mode.ToLowerInvariant()
$root = (New-Item -ItemType Directory -Path $OutputDirectory).FullName
$local = (New-Item -ItemType Directory -Path (Join-Path $root (-join [char[]](0x96e2,0x7dda,32,0x6e2c,0x8a66)))).FullName
$evidence = (New-Item -ItemType Directory -Path (Join-Path $root 'evidence')).FullName
$source = (Resolve-Path -LiteralPath $Packages).Path
$utf8 = New-Object System.Text.UTF8Encoding($false)
$report = [ordered]@{
    schema = 'b3d.host.1'
    platform = 'windows-x64'
    release_id = ''
    index_sha256 = $TrustedIndexSha256.ToLowerInvariant()
    mode = $Mode
    graphics = $Graphics.IsPresent
    stage = 'index'
    passed = $false
    clean_host_verified = $false
    mission_digest = ''
    server_ticks = $null
}
function Write-Record([string]$Name, [string]$Value) {
    [IO.File]::WriteAllText((Join-Path $evidence $Name), $Value, $utf8)
}
function Read-Record([string]$Name) {
    return [IO.File]::ReadAllText((Join-Path $evidence $Name), $utf8) | ConvertFrom-Json
}
function Get-Digest([string]$File) {
    (Get-FileHash -Algorithm SHA256 -LiteralPath $File).Hash.ToLowerInvariant()
}
function Confirm-Result([bool]$Condition, [string]$Detail) {
    if (!$Condition) { throw ($report.stage + ' failed: ' + $Detail) }
}
function Expand-Product([string]$Role) {
    $report.stage = 'verify-' + $Role
    $name = "b3d-$Role-windows-x64.zip"
    $row = @($index.packages | Where-Object { $_.filename -ceq $name })
    Confirm-Result ($row.Count -eq 1) $name
    $archive = Join-Path $root $name
    Copy-Item -LiteralPath (Join-Path $source $name) -Destination $archive
    Confirm-Result ((Get-Digest $archive) -ceq $row[0].artifact_id) 'archive SHA256'
    $dest = Join-Path $local $Role
    Expand-Archive -LiteralPath $archive -DestinationPath $dest
    $manifest = Join-Path $dest 'manifest.json'
    Confirm-Result ((Get-Digest $manifest) -ceq $row[0].manifest_digest) 'manifest SHA256'
    Copy-Item -LiteralPath $manifest -Destination (Join-Path $evidence "$Role-manifest.json")
    $files = (Read-Record "$Role-manifest.json").files
    foreach ($file in $files) {
        $hash = Get-Digest (Join-Path $dest $file.path)
        Confirm-Result ($hash -ceq $file.sha256) $file.path
        if ($file.path -match '^b3d-(server|player|client)\.exe$') {
            [IO.File]::AppendAllText((Join-Path $evidence 'binaries.txt'), "$hash  $($file.path)" + [Environment]::NewLine, $utf8)
        }
    }
    Confirm-Result ($files.path -ccontains "b3d-$Role.exe") 'missing executable'
    if ($Role -eq 'player') { Confirm-Result ($files.path -ccontains 'b3d-client.exe') 'missing client' }
    return Join-Path $dest "b3d-$Role.exe"
}

function Invoke-Product([string]$Label, [string]$Exe, [string]$Arguments, [int]$Expected=0, [string]$Request='') {
    # Every argument string is a fixed sequence of space-free literals.
    $report.stage = $Label
    $p = New-Object System.Diagnostics.Process
    $p.StartInfo.FileName = $Exe
    $p.StartInfo.WorkingDirectory = $evidence
    $p.StartInfo.Arguments = $Arguments
    $p.StartInfo.UseShellExecute = $false
    $p.StartInfo.CreateNoWindow = $true
    $p.StartInfo.RedirectStandardOutput = $true
    $p.StartInfo.RedirectStandardError = $true
    $p.StartInfo.RedirectStandardInput = $true
    $p.StartInfo.StandardOutputEncoding = $utf8
    $p.StartInfo.StandardErrorEncoding = $utf8
    try {
        [void]$p.Start()
        $stdout = $p.StandardOutput.ReadToEndAsync()
        $stderr = $p.StandardError.ReadToEndAsync()
        if ($Request) {
            Write-Record "$Label.request" $Request
            $p.StandardInput.WriteLine($Request)
        }
        $p.StandardInput.Close()
        if (!$p.WaitForExit(1200000)) {
            $p.Kill()
            throw "$Label timeout"
        }
        Write-Record "$Label.json" $stdout.Result
        Write-Record "$Label.stderr" $stderr.Result
        $commandName = if ($Challenge) { [IO.Path]::GetFileName($Exe) } else { $Exe }
        $line = ('"{0}" {1} => {2}' -f $commandName,$Arguments,$p.ExitCode)
        [IO.File]::AppendAllText((Join-Path $evidence 'commands.txt'), $line + [Environment]::NewLine, $utf8)
        Confirm-Result ($p.ExitCode -eq $Expected) $line
        return Read-Record "$Label.json"
    } finally { $p.Dispose() }
}

function Invoke-Net([string]$Label, [string]$Verb, [string[]]$Targets, [hashtable]$Params, [string]$Exe, [int]$Expected=0) {
    $request = @{
        protocol='1.0'; request_id="host-$Label$challengeSuffix"; operation="game.net.$Verb"
        targets=$Targets; parameters=$Params
    } | ConvertTo-Json -Compress -Depth 8
    $reply = Invoke-Product $Label $Exe '--root ../authority --request' $Expected $request
    if ($Challenge) { Confirm-Result ($reply.request_id -ceq "host-$Label$challengeSuffix") 'request challenge' }
    Confirm-Result ($reply.success -eq ($Expected -eq 0)) $Verb
    return $reply
}

Write-Output "Evidence: $evidence"
try {
    Write-Record 'os.txt' ([Environment]::OSVersion.VersionString)
    $indexPath = Join-Path $evidence 'index.json'
    Copy-Item -LiteralPath (Join-Path $source 'index.json') -Destination $indexPath
    Confirm-Result ((Get-Digest $indexPath) -ceq $report.index_sha256) 'index SHA256'
    $index = Read-Record 'index.json'
    Confirm-Result ($index.release_id -cmatch '^[a-f0-9]{64}$' -and $index.external_distribution -eq $false) 'preview index'
    $report.release_id = $index.release_id
    if ($Mode -ne 'server') { $player = Expand-Product 'player' }
    if ($Mode -ne 'player') { $server = Expand-Product 'server' }

    if ($Mode -ne 'server') {
        $null = Invoke-Product 'capabilities' $player '--capabilities'
        $ref = Invoke-Product 'reference' $player '--headless --trace route.jsonl --ticks 36000'
        Confirm-Result ($ref.digest -cmatch '^[a-f0-9]{64}$' -and $ref.tick -eq 5207 -and $ref.renderer.backend -eq 'none' -and
            $ref.policy.status -eq 'completed' -and $ref.observation.beacon -and $ref.observation.returned -and
            $ref.observation.rewards -eq 1 -and $ref.observation.landmarks.Count -eq 7) 'mission'
        $report.mission_digest = $ref.digest
        $partial = Invoke-Product 'partial' $player '--headless --ticks 300 --save progress.save' 1
        Confirm-Result ($partial.saved -and $partial.policy.reason -eq 'tick_budget' -and $partial.policy.steps -eq 300) 'progress'
        $restored = Invoke-Product 'restored' $player '--headless --load progress.save --ticks 36000'
        Confirm-Result ($restored.loaded -and $restored.digest -ceq $ref.digest -and $restored.tick -eq 5207 -and
            $restored.observation.rewards -eq 1) 'restored progress'
        if ($Graphics) {
            foreach ($backend in 'd3d12','vulkan') {
                $capture = "$backend$challengeSuffix.bmp"
                $run = Invoke-Product $backend $player "--backend $backend --capture $capture --replay route.jsonl --save $backend.save"
                $gfx = $run.renderer
                if ($Challenge) { Confirm-Result ([IO.Path]::GetFileName($gfx.capture.path) -ceq $capture) 'capture challenge' }
                Confirm-Result ($gfx.backend -eq $backend -and !$gfx.fallbacks.Count -and $gfx.frames -gt 1 -and
                    $run.replayed -and $run.saved -and $run.digest -ceq $ref.digest -and $gfx.capture.hud -and
                    $gfx.capture.sha256 -ceq (Get-Digest (Join-Path $evidence $capture))) 'rendered replay'
                $loaded = Invoke-Product "$backend-restore" $player "--headless --load $backend.save --ticks 36000"
                Confirm-Result ($loaded.loaded -and $loaded.digest -ceq $ref.digest) 'rendered save'
            }
        }
    }
    if ($Mode -ne 'player') {
        $pair = @('island','control')
        $one = @('island')
        $client = if ($Mode -eq 'both') { Join-Path $local 'player\b3d-client.exe' } else { $server }
        try {
            $start = Invoke-Net 'start' 'start' $pair @{profile='island';seed=1} $server
            foreach ($field in 'action_digest','schema_digest','simulation_digest','network_version','physics_profile','tick_rate') {
                Confirm-Result ($start.result.items[0].handshake.$field -ceq $index.compatibility.network.$field) $field
            }
            $modules = (Get-Process -Id $start.result.server_pid).Modules.ModuleName
            Write-Record 'server-modules.txt' ($modules -join [Environment]::NewLine)
            Confirm-Result ($modules.Count -gt 0 -and !($modules -match '^(user32\.|gdi32|d3d|dxgi\.|vulkan|winmm\.|xaudio|opengl32\.)')) 'server dependencies'
            $bad = Invoke-Net 'mismatch' 'join' $one @{caller='guest';player_id='bad';role='player';handshake=@{simulation_digest='wrong'}} $client 5
            Confirm-Result ($bad.error.code -eq 'REVISION_CONFLICT' -and $bad.error.details.differences.simulation_digest.received -eq 'wrong') 'mismatch'
            $ok = Invoke-Net 'join' 'join' $one @{caller='guest';player_id='guest';role='player'} $client
            Confirm-Result ($ok.result.items[0].ready) 'valid join'
            $null = Invoke-Net 'step' 'step' $one @{ticks=12} $server
            $items = (Invoke-Net 'inspect' 'inspect' $pair @{} $server).result.items
            Confirm-Result ($items[0].instance_id -eq 'island' -and $items[0].tick -eq 12 -and $items[0].active_players -eq 1 -and
                $items[1].instance_id -eq 'control' -and $items[1].tick -eq 0 -and $items[1].active_players -eq 0) 'world isolation'
            $report.server_ticks = @($items[0].tick, $items[1].tick)
        } finally {
            $previous = $report.stage
            $stopped = Invoke-Net 'stop' 'stop' $pair @{} $server
            Confirm-Result $stopped.result.shutdown 'shutdown'
            $report.stage = $previous
        }
    }
    $report.stage = 'done'
    $report.passed = $true
} finally {
    $json = $report | ConvertTo-Json
    Write-Record 'report.json' $json
    $checksums = Get-ChildItem -LiteralPath $evidence -File | Sort-Object Name | ForEach-Object {
        (Get-Digest $_.FullName) + '  ' + $_.Name
    }
    Write-Record 'SHA256SUMS' (($checksums -join [char]10) + [char]10)
    Write-Output $json
}
