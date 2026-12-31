<#
.SYNOPSIS
    Make `silvia` a command in every new terminal (PowerShell, cmd, Git Bash),
    without activating the virtual environment.

.DESCRIPTION
    Puts a copy of the project venv's `silvia.exe` launcher in a folder on your
    user PATH (default: %USERPROFILE%\.local\bin, which uv and pipx also use).
    The launcher starts the venv's own Python, so:
      * dependencies stay inside .venv (nothing is installed globally);
      * the install is editable: code changes in the repo apply immediately;
      * SILVIA works on whichever folder you start it in.
    If the folder is not on your user PATH it is appended to the *user* PATH
    (never the system PATH; no administrator rights needed).

    If .venv does not exist yet, it is created and the project installed into
    it (`pip install -e .`).

.PARAMETER Uninstall
    Remove the launcher, and the PATH entry if this script added it.

.PARAMETER BinDir
    Folder to put the launcher in. Default: %USERPROFILE%\.local\bin

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\install_silvia_command.ps1
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\install_silvia_command.ps1 -Uninstall
#>
param(
    [switch]$Uninstall,
    [string]$BinDir = (Join-Path $env:USERPROFILE ".local\bin")
)
$ErrorActionPreference = "Stop"

$Repo       = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $Repo ".venv\Scripts\python.exe"
$VenvExe    = Join-Path $Repo ".venv\Scripts\silvia.exe"
$Target     = Join-Path $BinDir "silvia.exe"
$Marker     = Join-Path $BinDir ".silvia-added-to-path"

function Test-OnUserPath([string]$dir) {
    $want = $dir.TrimEnd('\')
    $parts = ([Environment]::GetEnvironmentVariable("Path", "User") -split ";") |
        Where-Object { $_ } | ForEach-Object { [Environment]::ExpandEnvironmentVariables($_).TrimEnd('\') }
    return [bool]($parts | Where-Object { $_ -ieq $want })
}

function Test-IsOurLauncher([string]$path) {
    # pip's launcher embeds "#!<python.exe>" before its zip payload.
    if (-not (Test-Path $path)) { return $false }
    $text = [Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($path))
    return $text.Contains("#!$VenvPython")
}

if ($Uninstall) {
    if (Test-Path $Target) {
        if (Test-IsOurLauncher $Target) {
            Remove-Item $Target -Force
            Write-Host "Removed $Target"
        } else {
            Write-Warning "$Target does not point at this repo's .venv; left it alone."
        }
    } else {
        Write-Host "No launcher at $Target."
    }
    if (Test-Path $Marker) {
        $kept = ([Environment]::GetEnvironmentVariable("Path", "User") -split ";") |
            Where-Object { $_ -and ($_.TrimEnd('\') -ine $BinDir.TrimEnd('\')) }
        [Environment]::SetEnvironmentVariable("Path", ($kept -join ";"), "User")
        Remove-Item $Marker -Force
        Write-Host "Removed $BinDir from your user PATH (this script had added it)."
    }
    Write-Host "Done. The project and its .venv are untouched."
    return
}

# 1. The venv and the editable install.
if (-not (Test-Path $VenvExe)) {
    Write-Host "No .venv\Scripts\silvia.exe yet: creating .venv and installing SILVIA into it..."
    if (-not (Test-Path $VenvPython)) {
        $py = Get-Command py -ErrorAction SilentlyContinue
        if ($py) { & py -3 -m venv (Join-Path $Repo ".venv") }
        else     { & python -m venv (Join-Path $Repo ".venv") }
        if ($LASTEXITCODE -ne 0) { throw "Could not create .venv (is Python 3.11+ installed?)" }
    }
    & $VenvPython -m pip install -e $Repo
    if ($LASTEXITCODE -ne 0) { throw "pip install -e failed; see the output above." }
}

# 2. The launcher.
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
if ((Test-Path $Target) -and -not (Test-IsOurLauncher $Target)) {
    Write-Warning "Replacing an existing $Target that pointed somewhere else."
}
Copy-Item $VenvExe $Target -Force
Write-Host "Installed $Target -> $VenvPython"

# 3. PATH (user PATH only, and only if missing).
if (Test-OnUserPath $BinDir) {
    Write-Host "$BinDir is already on your user PATH."
} else {
    $current = [Environment]::GetEnvironmentVariable("Path", "User")
    $new = if ($current) { $current.TrimEnd(";") + ";" + $BinDir } else { $BinDir }
    [Environment]::SetEnvironmentVariable("Path", $new, "User")
    New-Item -ItemType File -Force -Path $Marker | Out-Null
    Write-Host "Added $BinDir to your user PATH."
}
if (-not (($env:Path -split ";") | Where-Object { $_.TrimEnd('\') -ieq $BinDir.TrimEnd('\') })) {
    $env:Path = "$env:Path;$BinDir"   # this window too
}

# 4. Check it runs.
$version = & $Target --version
if ($LASTEXITCODE -ne 0) { throw "The installed command did not run." }
Write-Host ""
Write-Host "OK: $version"
Write-Host "Open a new terminal anywhere and run: silvia status"
Write-Host "Re-run this script after recreating .venv. Remove with -Uninstall."
