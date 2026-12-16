# Write frontend/.env.local with the Cognito login settings, for `npm run dev`.
# Run from anywhere after `terraform apply`:  .\scripts\write_frontend_env.ps1
# The file is in .gitignore. Restart `npm run dev` afterwards so Vite reads it.
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent

function Get-TfOutput([string]$Name) {
    $value = terraform -chdir="$root\terraform" output -raw $Name
    if ($LASTEXITCODE -ne 0) { throw "terraform output $Name failed. Did you run terraform apply?" }
    return $value
}

$lines = @(
    "VITE_COGNITO_AUTHORITY=$(Get-TfOutput cognito_authority)"
    "VITE_COGNITO_CLIENT_ID=$(Get-TfOutput cognito_client_id)"
    "VITE_COGNITO_DOMAIN=$(Get-TfOutput cognito_domain)"
)

$path = Join-Path $root "frontend\.env.local"
# UTF-8 without BOM, so Vite reads the first variable name correctly.
[System.IO.File]::WriteAllLines($path, $lines)
Write-Host "Wrote $path"
