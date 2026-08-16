[CmdletBinding()]
param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments)

$repoRoot = Split-Path -Parent $PSScriptRoot
& python (Join-Path $repoRoot 'tools\init.py') @Arguments
exit $LASTEXITCODE
