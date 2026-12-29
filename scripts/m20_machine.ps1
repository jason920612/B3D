# Windows PowerShell 5.1 or PowerShell 7 x64. No host IDs, paths, accounts or addresses.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$OutputFile,
    [string]$Index,
    [ValidatePattern('^[A-Fa-f0-9]{64}$')][string]$TrustedIndexSha256,
    [ValidatePattern('^[A-Fa-f0-9]{64}$')][string]$TrustedNinjaSha256,
    [switch]$SharedHost
)
$ErrorActionPreference = 'Stop'
if (-not [Environment]::Is64BitProcess -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64') {
    throw 'Run from 64-bit Windows PowerShell or PowerShell 7 on x64 Windows'
}
if ([bool]$Index -ne [bool]$TrustedIndexSha256) { throw 'Specify both Index and TrustedIndexSha256' }
$output = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputFile)
if (Test-Path -LiteralPath $output) { throw 'Output exists' }
if (-not [IO.Directory]::Exists([IO.Path]::GetDirectoryName($output))) { throw 'Output directory missing' }
$hash = $null
$release = $null
if ($Index) {
    $hash = (Get-FileHash -LiteralPath $Index -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($hash -ne $TrustedIndexSha256) { throw 'Index digest mismatch' }
    $release = (Get-Content -LiteralPath $Index -Raw -Encoding UTF8 | ConvertFrom-Json).release_id
    if ($release -isnot [string] -or $release -cnotmatch '^[a-f0-9]{64}$' -or
        (Get-FileHash -LiteralPath $Index -Algorithm SHA256).Hash -ne $hash) {
        throw 'Invalid index'
    }
}

function Get-NumericVersion([string]$Path) {
    $v = [Diagnostics.FileVersionInfo]::GetVersionInfo($Path)
    $number = '{0}.{1}.{2}.{3}' -f $v.FileMajorPart,$v.FileMinorPart,$v.FileBuildPart,$v.FilePrivatePart
    if ($number -ne '0.0.0.0') { return $number }
    return $null
}

# Processor feature constants from winnt.h. Report a bounded feature set, not a CPU fingerprint.
if (-not ('B3DMachineFeatures' -as [type])) {
    Add-Type -TypeDefinition @"
using System.Runtime.InteropServices;
public static class B3DMachineFeatures {
    [DllImport("kernel32.dll")]
    public static extern bool IsProcessorFeaturePresent(uint feature);
}
"@
}
$features = [ordered]@{sse=6; sse2=10; sse3=13; cx16=14; rdtscp=32; ssse3=36; sse4_1=37; sse4_2=38; avx=39; avx2=40; avx512f=41}
$instructions = @($features.Keys | Where-Object { [B3DMachineFeatures]::IsProcessorFeaturePresent($features[$_]) })
$os = Get-CimInstance Win32_OperatingSystem -Property Caption,Version,TotalVisibleMemorySize
$cpu = @(Get-CimInstance Win32_Processor -Property Name,NumberOfLogicalProcessors)
$logical = ($cpu | Measure-Object -Property NumberOfLogicalProcessors -Sum).Sum
$drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($output))
$system = [Environment]::SystemDirectory
$libraries = [ordered]@{}
foreach ($name in @('kernel32.dll','ntdll.dll','kernelbase.dll','user32.dll','ucrtbase.dll','d3d12.dll',
    'dxgi.dll','vulkan-1.dll','xinput1_4.dll','xaudio2_9.dll','vcruntime140.dll','msvcp140.dll')) {
    $path = Join-Path $system $name
    $libraries[$name] = $null
    if ([IO.File]::Exists($path)) {
        $libraries[$name] = [ordered]@{
            sha256 = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
            version = Get-NumericVersion $path
        }
    }
}
# Read executable version metadata. Only start Ninja if explicitly pinned by the caller.
$tools = [ordered]@{powershell=$PSVersionTable.PSVersion.ToString()}
foreach ($tool in @('cl','link','clang','cmake','ninja','vulkaninfo','tar')) {
    $application = Get-Command -Name "$tool.exe" -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1
    $tools[$tool] = $null
    if ($application -and $application.Source -match '^[a-zA-Z]:\\') {
        $tools[$tool] = Get-NumericVersion $application.Source
    }
    if ($tool -eq 'ninja' -and $TrustedNinjaSha256) {
        if (-not $application -or $application.Source -notmatch '^[a-zA-Z]:\\' -or
            (Get-FileHash -LiteralPath $application.Source -Algorithm SHA256).Hash -ne $TrustedNinjaSha256) {
            throw 'Ninja missing or digest mismatch'
        }
        $version = & $application.Source --version
        if ($LASTEXITCODE -ne 0 -or $version -isnot [string] -or $version -notmatch '^[0-9]+(\.[0-9]+)+[A-Za-z0-9.+_-]*$') {
            throw 'Unexpected Ninja version'
        }
        $tools[$tool] = $version
    }
}
# Win32_VideoController.AdapterRAM is 32 bit. Do not use it to infer VRAM on large devices.
$nvidia = Join-Path $system 'nvidia-smi.exe'
$memoryByName = @{}
if ([IO.File]::Exists($nvidia)) {
    try {
        $lines = @(& $nvidia '--query-gpu=name,memory.total' '--format=csv,noheader,nounits' 2>$null)
        if ($LASTEXITCODE -eq 0) {
            foreach ($line in $lines) {
                if ($line -match '^([^,]+),\s*(\d+)$') {
                    $memoryByName[$Matches[1]] = @($memoryByName[$Matches[1]]) + [long]$Matches[2] * 1MB
                }
            }
        }
    } catch { $memoryByName = @{} }
}
$adapters = @(foreach ($video in Get-CimInstance Win32_VideoController -Property Name,DriverVersion,Status) {
    $mem = @($memoryByName[$video.Name] | Where-Object { $_ -gt 0 })
    $bytes = $null
    if ($mem.Count -eq 1) { $bytes = $mem[0] }
    [ordered]@{name=$video.Name; driver_version=$video.DriverVersion; memory_bytes=$bytes
        source='Win32_VideoController'; status=$video.Status}
})
$shared = $null
if ($SharedHost) { $shared = $true }
$record = [ordered]@{
    schema='b3d.machine.1'; platform='windows-x64'; release_id=$release; index_sha256=$hash
    measured_at=[datetime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ')
    environment='unknown'; shared_host=$shared; clean_host_verified=$false
    os=[ordered]@{name=$os.Caption; version=$os.Version; kernel=$libraries['ntdll.dll'].version; arch='x86_64'}
    cpu=[ordered]@{model=$cpu[0].Name.Trim(); logical_processors=[int]$logical; instructions=$instructions}
    memory=[ordered]@{total_bytes=[long]$os.TotalVisibleMemorySize * 1024}
    storage=[ordered]@{filesystem=$drive.DriveFormat; total_bytes=$drive.TotalSize; available_bytes=$drive.AvailableFreeSpace}
    gpu=[ordered]@{adapters=$adapters; vulkan_loader=[bool]$libraries['vulkan-1.dll']
        d3d12_loader=[bool]$libraries['d3d12.dll']; hardware_backend_verified=$false}
    libraries=$libraries; tools=$tools
    limitations=@('inventory_only','physical_host_unverified','clean_host_unverified','graphics_backend_unverified','system_library_sample')
}
$utf8 = [Text.UTF8Encoding]::new($false)
$data = $utf8.GetBytes(($record | ConvertTo-Json -Depth 8) + "`n")
$stream = [IO.File]::Open($output,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
try { $stream.Write($data,0,$data.Length) } finally { $stream.Dispose() }
(Get-FileHash -LiteralPath $output -Algorithm SHA256).Hash.ToLowerInvariant()
