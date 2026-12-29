# Windows x64 MSVC, Vulkan SDK and Python 3.11+.
[CmdletBinding()]
param(
    [string]$BuildDir = "$PSScriptRoot\..\.runtime\m7\build",
    [ValidateSet("Release", "Debug", "RelWithDebInfo")][string]$Config = "Release",
    [string[]]$Target = @(),
    [ValidateRange(1,1024)][int]$Jobs = [Math]::Min([Environment]::ProcessorCount, 8),
    [switch]$EnvironmentOnly,
    [switch]$ConfigureOnly
)
$ErrorActionPreference = 'Stop'
$PSBoundParameters['BuildDir'] = $BuildDir
& "$PSScriptRoot\build_m6.ps1" -Render @PSBoundParameters
