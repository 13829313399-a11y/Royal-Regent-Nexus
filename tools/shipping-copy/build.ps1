# Build the portable .NET Framework desktop helper. Does not start or install it.
$ErrorActionPreference = 'Stop'
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$target = Join-Path $PSScriptRoot '../../src/features/shipping-management/assets/shipping-copy-windows.zip'
$stage = Join-Path ([IO.Path]::GetTempPath()) ('rr-copy-build-' + [guid]::NewGuid().ToString('N'))
$program = Join-Path $stage 'RR-Shipping-Copy.exe'
New-Item -ItemType Directory -Path $stage | Out-Null
try {
    & $compiler /nologo /codepage:65001 /target:winexe /optimize+ "/out:$program" /reference:System.Windows.Forms.dll /reference:System.Drawing.dll "/resource:$PSScriptRoot\Bridge.html,Bridge.html" "$PSScriptRoot\ShippingCopy.cs"
    if ($LASTEXITCODE -ne 0) { throw 'Could not build shipping copy helper.' }
    Compress-Archive -LiteralPath $program -DestinationPath $target -Force
    Get-FileHash -LiteralPath $target
} finally {
    if (Test-Path -LiteralPath $program) { Remove-Item -LiteralPath $program }
    [IO.Directory]::Delete($stage, $false)
}
