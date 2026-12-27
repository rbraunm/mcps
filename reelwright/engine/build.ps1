# Builds the compositing engine into engine\built: the host for the graphics card, the shaders as SPIR-V with what each
# takes, and the reference for the tests (the same shaders as C++ on the processor).
# Needs Visual Studio 2022 with C++ and the Vulkan SDK 1.4 (VULKAN_SDK, which its installer sets).
$ErrorActionPreference = 'Stop'
$engineFolder = $PSScriptRoot
$builtFolder = Join-Path $engineFolder 'built'
if (-not $env:VULKAN_SDK -or -not (Test-Path (Join-Path $env:VULKAN_SDK 'Bin\slangc.exe'))) {
  throw 'The Vulkan SDK is not installed (VULKAN_SDK names no folder with Bin\slangc.exe): winget install --id KhronosGroup.VulkanSDK --exact --scope machine'
}
$finder = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
$studio = if (Test-Path $finder) { & $finder -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath }
if (-not $studio) {
  throw 'Visual Studio 2022 with its C++ tools is not installed.'
}
$variables = Join-Path $studio 'VC\Auxiliary\Build\vcvars64.bat'
$slangCompiler = Join-Path $env:VULKAN_SDK 'Bin\slangc.exe'
New-Item -ItemType Directory -Force $builtFolder | Out-Null
$manifest = Join-Path $builtFolder 'built.json'
if (Test-Path $manifest) { Remove-Item $manifest }

$commands = @('@echo off', "call `"$variables`" >nul 2>nul || exit /b 1", "cd /d `"$engineFolder`"")
$compile = 'cl /nologo /std:c++17 /O2 /EHsc /MD /utf-8 /DNDEBUG'
$commands += "$compile /W3 /I`"%VULKAN_SDK%\Include`" host\engine.cpp /Fe:built\reelwrightEngine.exe /Fo:built\engine.obj /link `"%VULKAN_SDK%\Lib\vulkan-1.lib`" || exit /b 1"
$commands += "$compile /W3 host\processor.cpp /Fe:built\reelwrightProcessor.exe /Fo:built\processor.obj || exit /b 1"
$kernels = Get-ChildItem (Join-Path $engineFolder 'shaders') -Filter '*.slang' | Where-Object { $_.BaseName -ne 'common' } | Sort-Object Name
foreach ($kernel in $kernels) {
  $name = $kernel.BaseName
  $shader = "`"$slangCompiler`" shaders\$name.slang -entry work -stage compute -warnings-as-errors all"
  $commands += "$shader -target spirv -O2 -fp-mode precise -o built\$name.spv -reflection-json built\$name.json || exit /b 1"
  $commands += "$shader -target cpp -line-directive-mode none -o built\$name.cpp || exit /b 1"
  # The translated shader is C++ of its own making, with warnings that say nothing about the shader.
  $commands += "$compile /arch:AVX2 /fp:precise /LD /w /I`"%VULKAN_SDK%\Include\slang`" built\$name.cpp /Fe:built\$name.dll /Fo:built\ >nul || exit /b 1"
}
$script = Join-Path $builtFolder 'build.cmd'
Set-Content -Encoding ascii $script $commands
& cmd.exe /d /c $script
if ($LASTEXITCODE -ne 0) { throw "The engine was not built (exit code $LASTEXITCODE)." }

# What it was built from: the server refuses an engine built from other sources than lie here.
$sources = Get-ChildItem (Join-Path $engineFolder 'host'), (Join-Path $engineFolder 'shaders') -File | Sort-Object Name
$sourceHashes = @{}
foreach ($source in $sources) { $sourceHashes[$source.Name] = (Get-FileHash -Algorithm SHA256 $source.FullName).Hash.ToLower() }
Set-Content -Encoding ascii $manifest (ConvertTo-Json @{ sources = $sourceHashes; kernels = @($kernels | ForEach-Object { $_.BaseName }) })
Write-Host "Built the engine with $($kernels.Count) kernels into $builtFolder"
