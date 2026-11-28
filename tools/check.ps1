# Full repository check: style (ruff), then tests (pytest).
# Usage, from the repository root:  powershell -ExecutionPolicy Bypass -File tools/check.ps1
# Exit code: 0 when everything is green, non-zero as soon as a step fails.
# The script restores the current folder and the environment variables at the end,
# even when it is run directly in an open console.

$ErrorActionPreference = "Stop"

function Invoke-Verification {
    # Work from the repository root, whatever the calling folder.
    $root = Split-Path -Parent $PSScriptRoot
    Set-Location $root

    $python = Join-Path $root ".venv\Scripts\python.exe"
    if (-not (Test-Path $python)) {
        Write-Host "FAILED: no .venv environment. Create it with: py -3.12 -m venv .venv"
        return 2
    }

    # The simbrm package is imported from src/ (no installation needed).
    $env:PYTHONPATH = Join-Path $root "src"
    # The interface tests run without a screen.
    $env:QT_QPA_PLATFORM = "offscreen"

    Write-Host "== 1/2 Style (ruff) =="
    & $python -m ruff check src tests | Out-Host
    if ($LASTEXITCODE -ne 0) {
        Write-Host "FAILED: ruff found style problems."
        return $LASTEXITCODE
    }

    Write-Host "== 2/2 Tests (pytest) =="
    & $python -m pytest -q | Out-Host
    if ($LASTEXITCODE -ne 0) {
        Write-Host "FAILED: at least one test does not pass."
        return $LASTEXITCODE
    }

    Write-Host "OK: style and tests are green."
    return 0
}

# Save the console state, restored in the finally block.
$oldPythonPath = $env:PYTHONPATH
$oldQtPlatform = $env:QT_QPA_PLATFORM
Push-Location
try {
    $code = Invoke-Verification
}
finally {
    Pop-Location
    $env:PYTHONPATH = $oldPythonPath
    $env:QT_QPA_PLATFORM = $oldQtPlatform
}
exit $code
