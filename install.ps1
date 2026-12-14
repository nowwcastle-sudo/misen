# misen installer wrapper for Windows PowerShell 5.1 and PowerShell 7. It delegates to `python -m misen install`.
# Keep this file ASCII without a byte order mark.
#   powershell -ExecutionPolicy Bypass -File .\install.ps1 -Agents claude,codex -DryRun
param(
  [string[]]$Agents = @(),
  [switch]$DryRun,
  [switch]$Json,
  [string]$Source = ''
)

& {
  $ErrorActionPreference = 'Stop'
  $root = $PSScriptRoot
  if (-not $root) { throw 'Run install.ps1 from a downloaded copy of the misen folder.' }
  $python = Get-Command python -ErrorAction SilentlyContinue
  if (-not $python) { $python = Get-Command py -ErrorAction SilentlyContinue }
  if (-not $python) { throw 'Python 3.10 or later is required: https://www.python.org' }
  $arguments = @('-m', 'misen', 'install')
  if ($Agents.Count -gt 0) { $arguments += @('--agents', ($Agents -join ',')) }
  if ($DryRun) { $arguments += '--dry-run' }
  if ($Json) { $arguments += '--json' }
  if (-not $Source) { $Source = $root }
  $arguments += @('--source', $Source)
  $saved = $env:PYTHONPATH
  $env:PYTHONPATH = if ($saved) { "$root;$saved" } else { $root }
  try {
    & $python.Source @arguments
    $code = $LASTEXITCODE
  } finally {
    $env:PYTHONPATH = $saved
  }
  exit $code
}
