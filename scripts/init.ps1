[CmdletBinding()]
param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments)

$repoRoot = Split-Path -Parent $PSScriptRoot
$python = Get-Command -Name python -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
if ($null -eq $python) {
    [Console]::Error.WriteLine('init.ps1: python interpreter unavailable')
    exit 127
}

$previousErrorActionPreference = $ErrorActionPreference
$ErrorActionPreference = 'Stop'
$LASTEXITCODE = $null
try {
    & $python.Path (Join-Path $repoRoot 'tools\init.py') @Arguments
    $exitCode = $LASTEXITCODE
} catch {
    [Console]::Error.WriteLine('init.ps1: python interpreter unavailable')
    exit 127
} finally {
    $ErrorActionPreference = $previousErrorActionPreference
}

if ($null -eq $exitCode) {
    [Console]::Error.WriteLine('init.ps1: python interpreter unavailable')
    exit 127
}
exit $exitCode
