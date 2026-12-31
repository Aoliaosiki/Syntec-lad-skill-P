$ErrorActionPreference = 'Stop'

$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319\csc.exe'
if (-not (Test-Path -LiteralPath $csc)) {
    throw "csc.exe not found at $csc"
}

$root = Split-Path -Parent $PSScriptRoot
$outputDir = Join-Path $PSScriptRoot 'bin'
New-Item -ItemType Directory -Force -Path $outputDir | Out-Null

$helpers = @(
    @{ Source = 'LadSyntaxCheck.cs'; Output = 'LadSyntaxCheck.exe' }
)
if (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'LadSimRunner.cs')) {
    $helpers += @{
        Source = 'LadSimRunner.cs'
        Output = 'LadSimRunner.exe'
    }
}
if (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'CncMachineRunner.cs')) {
    $helpers += @{
        Source = 'CncMachineRunner.cs'
        Output = 'CncMachineRunner.exe'
    }
}
foreach ($helper in $helpers) {
    $source = Join-Path $PSScriptRoot $helper.Source
    $output = Join-Path $outputDir $helper.Output
    & $csc /nologo /target:exe /platform:x86 "/out:$output" $source
    if ($LASTEXITCODE -ne 0) {
        throw "csc failed for $($helper.Source) with exit code $LASTEXITCODE"
    }
    Write-Output "built $output"
}
