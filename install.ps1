<#
.SYNOPSIS
    Installs or updates Orvima.
.DESCRIPTION
    irm https://raw.githubusercontent.com/Sachitt-AV-08/orvima/main/install.ps1 | iex

    Uses uv, pipx or pip, whichever is found first. Git is not needed.
    From a saved copy: .\install.ps1 -Version main
#>
param(
    [string]$Version = "latest",
    [switch]$NoMcp
)

# In a function, and never `exit`: under `iex` that would close the user's terminal.
function Install-Orvima([string]$Version, [bool]$Mcp) {
    $repo = "https://github.com/Sachitt-AV-08/orvima"
    if ($Version -eq "latest") {
        try {
            $Version = (Invoke-RestMethod "https://api.github.com/repos/Sachitt-AV-08/orvima/releases/latest").tag_name
        } catch {
            Write-Host "Could not look up the latest release, so installing the newest code." -ForegroundColor Yellow
            $Version = "main"
        }
    }
    $name = if ($Mcp) { "orvima[mcp]" } else { "orvima" }
    $package = "$name @ $repo/archive/$Version.zip"
    Write-Host "Installing Orvima $Version..." -ForegroundColor Cyan

    if (Get-Command uv -ErrorAction SilentlyContinue) {
        & uv tool install --force $package
    } elseif (Get-Command pipx -ErrorAction SilentlyContinue) {
        & pipx install --force $package
    } elseif (Get-Command python -ErrorAction SilentlyContinue) {
        & python -m pip install --upgrade $package
    } else {
        Write-Host "Orvima needs uv, which brings its own Python. Install it, open a new terminal, and run this again:" -ForegroundColor Red
        Write-Host "  winget install astral-sh.uv"
        return
    }
    if ($LASTEXITCODE -ne 0) {
        Write-Host "The install did not finish. The reason is in the lines above." -ForegroundColor Red
        Write-Host "If Python is older than 3.10, install uv and run this again: winget install astral-sh.uv"
        return
    }

    Write-Host ""
    $found = Get-Command orvima -ErrorAction SilentlyContinue
    if ($found) {
        Write-Host "Installed: $(& orvima --version)" -ForegroundColor Green
        Write-Host "  $($found.Source)"
    } else {
        Write-Host "Installed. Open a new terminal so it can find the orvima command." -ForegroundColor Green
        if (Get-Command uv -ErrorAction SilentlyContinue) { Write-Host "Still not found? Run: uv tool update-shell" }
    }
    Write-Host ""
    Write-Host "Next:" -ForegroundColor Cyan
    Write-Host "  orvima doctor                        check your setup"
    Write-Host "  claude mcp add orvima -- orvima mcp  let Claude Code use your browser"
    Write-Host "  orvima keys add gemini               add a free AI key, to run tasks without Claude"
    Write-Host "Cursor and other AI apps: $repo#readme"
}

Install-Orvima -Version $Version -Mcp (-not $NoMcp)
