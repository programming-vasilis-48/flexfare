# Copy the Travelpayouts values from .env into this repo's GitHub Actions secrets,
# so the daily collect workflow can use them. Needs the GitHub CLI, logged in.
#
#     .\scripts\set_github_secrets.ps1
#
# Values are read from .env and passed straight to gh; they are never printed.

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $root '.env'
if (-not (Test-Path $envFile)) { throw ".env not found at $envFile" }

$gh = (Get-Command gh -ErrorAction SilentlyContinue).Source
if (-not $gh) { $gh = 'C:\Program Files\GitHub CLI\gh.exe' }

$values = @{}
foreach ($line in Get-Content $envFile) {
    if ($line -match '^\s*([A-Z_]+)\s*=\s*(.*?)\s*$') { $values[$Matches[1]] = $Matches[2] }
}

foreach ($name in 'TRAVELPAYOUTS_TOKEN', 'TRAVELPAYOUTS_MARKER') {
    $value = $values[$name]
    if ([string]::IsNullOrEmpty($value)) {
        Write-Host "skip $name (empty in .env)"
        continue
    }
    Push-Location $root
    try { & $gh secret set $name --body $value } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw "gh secret set $name failed" }
}
