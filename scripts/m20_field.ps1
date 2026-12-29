# Offline field evidence. Run inside a private, non-identifying directory on the test volume.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Packages,
    [Parameter(Mandatory)][string]$TrustedIndexSha256,
    [Parameter(Mandatory)][string]$OutputDirectory,
    [Parameter(Mandatory)][ValidateSet('player','server')][string]$Mode,
    [Parameter(Mandatory)][string]$Challenge,
    [Parameter(Mandatory)][string]$Alias,
    [switch]$SharedHost
)
$ErrorActionPreference = 'Stop'
if ($TrustedIndexSha256 -cnotmatch '^[a-f0-9]{64}\z' -or $Challenge -cnotmatch '^[a-f0-9]{64}\z' -or
    $Alias -cnotmatch '^[a-z][a-z0-9-]{0,31}\z') { throw 'Invalid index digest, challenge or alias' }
$Mode = $Mode.ToLowerInvariant()
$graphics = $Mode -eq 'player'
$dest = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)
if ($dest -notmatch '^[a-zA-Z]:\\' -or $dest -match '\\Users\\' -or
    ($env:USERPROFILE -and $dest.StartsWith($env:USERPROFILE + '\',[StringComparison]::OrdinalIgnoreCase))) {
    throw 'Use a private local directory outside user profiles. Capture paths appear in raw reports.'
}
$source = (Resolve-Path -LiteralPath $Packages).Path
$indexFile = Join-Path $source 'index.json'
$probe = Join-Path $PSScriptRoot 'm20_machine.ps1'
$runner = Join-Path $PSScriptRoot 'm20_host.ps1'
$utf8 = [Text.UTF8Encoding]::new($false)
function Get-FieldDigest([string]$File) {
    (Get-FileHash -Algorithm SHA256 -LiteralPath $File).Hash.ToLowerInvariant()
}
function Read-FieldRecord([string]$File) {
    [IO.File]::ReadAllText($File,$utf8) | ConvertFrom-Json
}
if ((Get-FieldDigest $indexFile) -cne $TrustedIndexSha256) { throw 'Index digest mismatch' }
$started = [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ')
$root = (New-Item -ItemType Directory -Path $dest).FullName
$before = Join-Path $root 'before.json'
$after = Join-Path $root 'after.json'
$test = Join-Path $root 'host'
$first = & $probe -OutputFile $before -Index $indexFile -TrustedIndexSha256 $TrustedIndexSha256 -SharedHost:$SharedHost
try {
    & $runner -Packages $source -TrustedIndexSha256 $TrustedIndexSha256 -OutputDirectory $test -Mode $Mode -Graphics:$graphics -Challenge $Challenge | Out-Null
} finally {
    $last = & $probe -OutputFile $after -Index $indexFile -TrustedIndexSha256 $TrustedIndexSha256 -SharedHost:$SharedHost
}
if ((Get-FieldDigest $before) -cne $first -or (Get-FieldDigest $after) -cne $last) { throw 'Measurement changed' }
$evidence = Join-Path $test 'evidence'
$report = Read-FieldRecord (Join-Path $evidence 'report.json')
if ($report.passed -ne $true -or $report.mode -cne $Mode -or $report.graphics -ne $graphics -or
    $report.platform -cne 'windows-x64' -or $report.index_sha256 -cne $TrustedIndexSha256 -or
    $report.release_id -cne (Read-FieldRecord $before).release_id -or
    $report.release_id -cne (Read-FieldRecord $after).release_id) { throw 'Host evidence mismatch' }
$record = [ordered]@{
    schema='b3d.field.1'; platform=$report.platform; challenge=$Challenge; alias=$Alias
    release_id=$report.release_id; index_sha256=$TrustedIndexSha256; mode=$Mode; graphics=$graphics
    started_at=$started; finished_at=[DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ')
    before_sha256=$first; after_sha256=$last
    host_checksums_sha256=Get-FieldDigest (Join-Path $evidence 'SHA256SUMS')
}
$run = Join-Path $root 'run.json'
$data = $utf8.GetBytes(($record | ConvertTo-Json -Compress) + "`n")
$out = [IO.File]::Open($run,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
try { $out.Write($data,0,$data.Length) } finally { $out.Dispose() }
Get-FieldDigest $run
