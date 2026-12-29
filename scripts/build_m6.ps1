# Run from PowerShell on Windows. No Python or Blender is needed.
[CmdletBinding()]
param(
    [string]$BuildDir = "$PSScriptRoot\..\.runtime\m6\build",
    [ValidateSet("Release", "Debug", "RelWithDebInfo")][string]$Config = "Release",
    [string[]]$Target = @(),
    [ValidateRange(1,1024)][int]$Jobs = [Math]::Min([Environment]::ProcessorCount, 8),
    [switch]$EnvironmentOnly,
    [switch]$ConfigureOnly,
    [switch]$Render,
    [switch]$EnableModules,
    [string[]]$Modules = @("all")
)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path "$PSScriptRoot\..").Path
$BuildDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($BuildDir)

if (($env:VSCMD_ARG_TGT_ARCH -ne "x64") -or !(Get-Command cl.exe -ErrorAction SilentlyContinue)) {
    $finder = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
    if (!(Test-Path -LiteralPath $finder)) { throw "Install Visual Studio 2022 Build Tools with Desktop development with C++ and Windows SDK." }
    $vs = & $finder -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if (!$vs) { throw "Missing Visual C++ x64 tools." }
    $setup = Join-Path $vs 'Common7\Tools\VsDevCmd.bat'
    $variables = & cmd.exe /d /s /c "call `"$setup`" -no_logo -arch=x64 -host_arch=x64 >nul && set"
    if ($LASTEXITCODE) { throw "Cannot initialize x64 MSVC environment." }
    foreach ($line in $variables) {
        if ($line -match '^([^=]+)=(.*)$') {
            [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], 'Process')
        }
    }
}
if ($EnvironmentOnly) { return }
$missing = @('cl.exe','cmake.exe','ninja.exe','rc.exe','dumpbin.exe' |
    Where-Object { !(Get-Command $_ -ErrorAction SilentlyContinue) })
if ($missing.Count) { throw "Missing tools: $($missing -join ', ')" }

function Get-GameSources {
    $paths = @("$root\game\CMakeLists.txt", $PSCommandPath)
    $folders = @('src','plugins','tests','cmake','vendor')
    $paths += "$root\game\modules.cmake"
    if ($EnableModules) {
        $folders += $enabledModules
        $paths += "$PSScriptRoot\build_game.ps1"
    }
    if ($Render) {
        $folders += 'render'
        $paths += "$PSScriptRoot\build_m7.ps1"
    }
    foreach ($folder in $folders) {
        $paths += (Get-ChildItem -LiteralPath "$root\game\$folder" -Recurse -File |
            Where-Object Extension -In '.cpp','.hpp','.inl','.h','.cmake','.MIT','.py','.hlsl').FullName
    }
    foreach ($path in ($paths | Sort-Object)) {
        [ordered]@{
            name = $path.Substring($root.Length + 1).Replace('\','/')
            sha256 = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
        }
    }
}

$publish = !$ConfigureOnly -and !$Target.Count
$renderOption = if ($Render) { 'ON' } else { 'OFF' }
$moduleOption = if ($EnableModules) { 'ON' } else { 'OFF' }
& cmake.exe -S "$root\game" -B $BuildDir -G Ninja "-DB3D_RENDER=$renderOption" "-DB3D_MODULES=$moduleOption" "-DB3D_MODULE_LIST=$($Modules -join ',')" "-DCMAKE_BUILD_TYPE=$Config" "-DCMAKE_CXX_COMPILER:FILEPATH=$((Get-Command cl.exe).Source)"
if ($LASTEXITCODE) { throw "CMake configuration failed." }
if ($ConfigureOnly) { return }
if ($publish) {
    if ($EnableModules) { $enabledModules = @(Get-Content -LiteralPath "$BuildDir\b3d-modules.txt" | Where-Object { $_ }) }
    $sources = @(Get-GameSources)
}
$buildArgs = @('--build',$BuildDir,'--parallel',$Jobs)
if ($Target.Count) { $buildArgs += '--target'; $buildArgs += $Target }
& cmake.exe @buildArgs
if ($LASTEXITCODE) { throw "Native build failed." }
if (!$publish) { return }

# Exclude stale binaries from old builds and record only the current targets.
$outputs = @('b3d-game.exe', 'b3d_counter_v1.dll', 'b3d_counter_v2.dll', 'b3d_counter_bad.dll')
if ($EnableModules) {
    $outputs = @('b3d_counter_v1.dll', 'b3d_counter_v2.dll', 'b3d_counter_bad.dll')
    foreach ($program in (Get-Content -LiteralPath "$BuildDir\b3d-programs-$Config.txt")) {
        $path = [IO.Path]::GetFullPath($program)
        $prefix = $BuildDir.TrimEnd('\') + '\'
        if (!$path.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
            throw "Executable outside build directory: $path"
        }
        $outputs += $path.Substring($prefix.Length).Replace('\','/')
    }
} elseif (Select-String -LiteralPath "$BuildDir\CMakeCache.txt" -Pattern '^BUILD_TESTING:BOOL=ON$' -Quiet) {
    $outputs += Get-ChildItem -Path "$root\game\tests\*_test.cpp" -File |
        ForEach-Object { $_.BaseName + '.exe' }
    if ($Render) {
        $outputs += Get-ChildItem -Path "$root\game\render\tests\*_test.cpp" -File |
            ForEach-Object { $_.BaseName + '.exe' }
    }
}
$artifacts = foreach ($name in $outputs) {
    $path = Join-Path $BuildDir $name
    $deps = & dumpbin.exe /nologo /dependents $path
    if ($LASTEXITCODE) { throw "Cannot inspect dependencies of $name" }
    [ordered]@{
        name = $name
        sha256 = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
        imports = @($deps | Where-Object { $_ -match '^\s+\S+\.dll\s*$' } |
            ForEach-Object { $_.Trim() } | Sort-Object -Unique)
    }
}
if ($Render) {
    foreach ($name in 'manifest.json','build.py','baseline.hlsl','vs.dxil','ps.dxil','vs.spv','ps.spv') {
        $artifacts += [ordered]@{
            name = "shaders/$name"
            sha256 = (Get-FileHash -LiteralPath "$BuildDir\shaders\$name" -Algorithm SHA256).Hash.ToLowerInvariant()
            imports = @()
        }
    }
}
if (($sources | ConvertTo-Json -Compress) -ne (Get-GameSources | ConvertTo-Json -Compress)) {
    throw 'Sources changed during build. Rebuild before recording the manifest.'
}
$stl = Select-String -Path "$env:VCToolsInstallDir\include\yvals_core.h" -Pattern '^#define _MSVC_STL_UPDATE\s+(\d+)'
$manifest = [ordered]@{
    format = 1
    product = 'B3DGame'
    configuration = $Config
    compiler = "MSVC $((Get-Command cl.exe).FileVersionInfo.FileVersion)"
    toolset = $env:VCToolsVersion
    standard_library = "MSVC STL $($stl.Matches[0].Groups[1].Value)"
    sdk = $env:WindowsSDKVersion.TrimEnd('\')
    cmake = (& cmake.exe --version)[0]
    ninja = (& ninja.exe --version)
    language = 'C++23'
    cpu = 'x86-64 SSE2'
    fp = '/fp:strict'
    crt = 'static'
    dependency = [ordered]@{
        name = 'nlohmann/json'
        version = '3.11.3'
        source = 'https://github.com/nlohmann/json/releases/tag/v3.11.3'
        license = 'nlohmann-json-LICENSE.MIT'
    }
    sources = $sources
    artifacts = $artifacts
}
$destination = Join-Path $BuildDir 'build-manifest.json'
if ($EnableModules) { $manifest['modules'] = $enabledModules }
$temporary = "$destination.$PID.tmp"
[IO.File]::WriteAllText($temporary, ($manifest | ConvertTo-Json -Depth 6), [Text.UTF8Encoding]::new($false))
if ([IO.File]::Exists($destination)) {
    [IO.File]::Replace($temporary, $destination, [System.Management.Automation.Language.NullString]::Value)
} else {
    [IO.File]::Move($temporary, $destination)
}
Write-Output "Build manifest: $destination"
