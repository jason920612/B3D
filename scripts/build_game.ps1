# Windows x64. Accept both PowerShell arrays and comma-separated arguments.
[CmdletBinding()]
param(
    [string]$BuildDir = "$PSScriptRoot\..\.runtime\game\build",
    [ValidateSet("Release", "Debug", "RelWithDebInfo")][string]$Config = "Release",
    [string[]]$Modules = @("all"),
    [string[]]$Target = @(),
    [ValidateRange(1,1024)][int]$Jobs = [Math]::Min([Environment]::ProcessorCount, 8),
    [switch]$EnvironmentOnly,
    [switch]$ConfigureOnly,
    [switch]$Headless
)
$ErrorActionPreference = 'Stop'
$PSBoundParameters['BuildDir'] = $BuildDir
$PSBoundParameters['Modules'] = $Modules
$null = $PSBoundParameters.Remove('Headless')
& "$PSScriptRoot\build_m6.ps1" -Render:(!$Headless) -EnableModules @PSBoundParameters
