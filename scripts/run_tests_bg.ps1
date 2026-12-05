# Safe background test runner for Codex Desktop.
#
# WHY: running pytest in the foreground from a Codex Desktop task corrupts the
# task rollout (tool output is lost -> orphaned custom_tool_call records),
# which crashes/reloads the desktop app and interrupts the session. Always
# launch tests through this script and poll the log file instead.
#
# Usage (PowerShell):
#   powershell -ExecutionPolicy Bypass -File scripts\run_tests_bg.ps1
#   # -> prints PID and log path; tests keep running in the background.
#   Get-Content output\tests_bg.log -Wait   # watch progress (short, safe)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$venvPy = Join-Path $root '.venv\Scripts\python.exe'
if (Test-Path $venvPy) {
    $py = $venvPy
} else {
    $py = (Get-Command python -ErrorAction Stop).Source
}
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$logOut = Join-Path $root "output\tests_bg_$stamp.log"
$logErr = Join-Path $root "output\tests_bg_$stamp.err"
New-Item -ItemType Directory -Force -Path (Split-Path $logOut -Parent) | Out-Null

# Keep the background runner on exactly the same directory-level suite as CI.
# Extra pytest flags remain local runner concerns; target selection lives in the
# canonical Python entrypoint.
$runner = Join-Path $root 'scripts\run_test_suite.py'
$argList = @($runner, '--', '-p', 'no:cacheprovider')

$p = Start-Process -FilePath $py `
    -ArgumentList $argList `
    -WorkingDirectory $root `
    -RedirectStandardOutput $logOut `
    -RedirectStandardError $logErr `
    -WindowStyle Hidden `
    -PassThru

Write-Output "PID=$($p.Id)"
Write-Output "LOG=$logOut"
Write-Output "ERR=$logErr"
