# Windows launcher for the BRM simulator, without installing the package.
#
# Usage: right-click this file > "Run with PowerShell", or from the repository root:
#     powershell -ExecutionPolicy Bypass -File tools/run_simulator.ps1
# Option -DryRun: only checks that everything is ready (Python, packages), without opening the
# window, creating anything or waiting for Enter.
#
# The first time, the script creates the .venv environment (Python 3.12) in the repository and
# installs the packages of requirements.txt into it (Internet connection needed). It installs
# them again when the content of requirements.txt changes or when an installation failed: the
# marker file .venv\simbrm_ready.txt is written only after a successful installation and holds
# the SHA-256 fingerprint of requirements.txt ("sha256=<hex>"). The content is compared, not the
# file dates: a "git checkout" gives requirements.txt a new date without changing it. A marker
# without a fingerprint (older versions, including .venv\simbrm_pret.txt) means "not ready".
# Outside the repository, the simulator only writes its journal (%LOCALAPPDATA%\simbrm); pip
# keeps no cache (--no-cache-dir).
#
# Messages have no accents: Windows PowerShell 5.1 reads this file as ANSI.

param([Alias("Essai")][switch]$DryRun)  # -Essai: name used by older versions

$ErrorActionPreference = "Stop"

function Wait-Reading {
    # Window opened by "Run with PowerShell": it would close before the error message is read.
    # Wait for Enter, except in a dry run (automated tests).
    if (-not $DryRun) {
        Read-Host "Press Enter to close" | Out-Null
    }
}

function Test-Python312 {
    # The "py" launcher from python.org can find each installed version.
    # "Continue": a Python message on the error output must not stop the script.
    $ErrorActionPreference = "Continue"
    if ($null -eq (Get-Command py -ErrorAction SilentlyContinue)) {
        return $false
    }
    & py -3.12 -c "import sys" 2>$null | Out-Null
    return ($LASTEXITCODE -eq 0)
}

function Get-RequirementsHash([string]$root) {
    # SHA-256 fingerprint of the bytes of requirements.txt (hexadecimal). Computed with .NET:
    # Get-FileHash is not found when Windows PowerShell 5.1 is started from PowerShell 7: it
    # inherits PSModulePath, which then lists the modules of PowerShell 7 first.
    $bytes = [System.IO.File]::ReadAllBytes((Join-Path $root "requirements.txt"))
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        return ([System.BitConverter]::ToString($sha.ComputeHash($bytes))).Replace("-", "")
    }
    finally {
        $sha.Dispose()
    }
}

function Test-Ready([string]$root, [string]$python) {
    # Ready: .venv present and a marker holding the fingerprint of the current requirements.txt.
    $marker = Join-Path $root ".venv\simbrm_ready.txt"
    if (-not ((Test-Path -LiteralPath $python) -and (Test-Path -LiteralPath $marker))) {
        return $false
    }
    $match = Select-String -LiteralPath $marker -Pattern "sha256=([0-9A-Fa-f]{64})" |
        Select-Object -First 1
    if ($null -eq $match) {
        return $false  # marker of an older version, without fingerprint: install again
    }
    # -eq compares strings without regard to case (Python writes lower case, PowerShell upper).
    return ($match.Matches[0].Groups[1].Value -eq (Get-RequirementsHash $root))
}

function Initialize-Environment([string]$root, [string]$python) {
    # Create .venv if needed and install the packages; return 0 when all is well.
    if (Test-Ready $root $python) {
        return 0
    }
    if ($DryRun) {
        if (Test-Python312) {
            Write-Host "Python 3.12 found; .venv will be prepared at the first launch (without -DryRun)."
            return 2
        }
        Write-Host "FAILED: Python 3.12 not found (py launcher from python.org)."
        return 2
    }
    if (-not (Test-Path $python)) {
        if (-not (Test-Python312)) {
            Write-Host "FAILED: Python 3.12 not found."
            Write-Host "Install it from https://www.python.org (with the py launcher), then run this again."
            return 2
        }
        Write-Host "Creating the .venv environment..."
        & py -3.12 -m venv (Join-Path $root ".venv") | Out-Host
        if ($LASTEXITCODE -ne 0) {
            Write-Host "FAILED: cannot create .venv."
            return $LASTEXITCODE
        }
    }
    Write-Host "Installing the packages (a few minutes, depending on the connection)..."
    $requirements = Join-Path $root "requirements.txt"
    & $python -m pip install --disable-pip-version-check --no-cache-dir -r $requirements |
        Out-Host
    if ($LASTEXITCODE -ne 0) {
        Write-Host "FAILED: cannot install the packages (Internet connection?). Run this again."
        return $LASTEXITCODE
    }
    $marker = Join-Path $root ".venv\simbrm_ready.txt"
    Set-Content -Path $marker -Value "packages installed`r`nsha256=$(Get-RequirementsHash $root)"
    return 0
}

function Invoke-Launch {
    # Work from the repository root, whatever the calling folder.
    $root = Split-Path -Parent $PSScriptRoot
    Set-Location $root
    $python = Join-Path $root ".venv\Scripts\python.exe"

    $code = Initialize-Environment $root $python
    if ($code -ne 0) {
        return $code
    }

    # The simbrm package is imported from src/ (the package itself is not installed).
    $env:PYTHONPATH = Join-Path $root "src"
    $ErrorActionPreference = "Continue"  # see Test-Python312
    & $python -c "import PySide6, yaml, simbrm" 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "FAILED: packages missing in .venv. Delete the .venv folder, then run this again."
        return 3
    }
    if ($DryRun) {
        $version = & $python -m simbrm --version
        Write-Host "OK: ready to launch ($version)."
        return 0
    }

    Write-Host "Opening the simulator (close its window to finish)..."
    & $python -m simbrm | Out-Host  # output shown, not mixed with the return code
    if ($LASTEXITCODE -ne 0) {
        Write-Host "FAILED: the simulator stopped with code $LASTEXITCODE."
    }
    return $LASTEXITCODE
}

# Save the console state, restored in the finally block (as in check.ps1).
$oldPythonPath = $env:PYTHONPATH
Push-Location
try {
    $code = Invoke-Launch
}
catch {
    # Unexpected error: show it, and the window waits until it has been read.
    Write-Host "FAILED: $($_.Exception.Message)"
    $code = 1
}
finally {
    Pop-Location
    $env:PYTHONPATH = $oldPythonPath
}
if ($code -ne 0) {
    Wait-Reading
}
exit $code
