# Build the dashboard and deploy it to Amplify Hosting, then wait for the result.
# Run from anywhere:  .\scripts\deploy_frontend.ps1
# Needs: terraform apply already done, and `aws login --profile logSenseProject`.
param(
    [string]$AwsProfile = "logSenseProject",
    [string]$Branch = "main"
)

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$frontend = Join-Path $root "frontend"
$zip = Join-Path $frontend "dist.zip"

function Invoke-Checked([scriptblock]$Command, [string]$What) {
    $out = & $Command
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit code $LASTEXITCODE)." }
    return $out
}

# Old access-key variables override the profile, so drop them for this session.
Remove-Item Env:AWS_ACCESS_KEY_ID, Env:AWS_SECRET_ACCESS_KEY, Env:AWS_SESSION_TOKEN -ErrorAction SilentlyContinue
$env:AWS_PROFILE = $AwsProfile

function Get-TfOutput([string]$Name) {
    Invoke-Checked { terraform -chdir="$root\terraform" output -raw $Name } "terraform output $Name"
}

$appId = Get-TfOutput dashboard_app_id
$url   = Get-TfOutput dashboard_url

# Cognito login settings. Vite bakes VITE_* variables into the build
# (these take priority over frontend/.env.local).
$env:VITE_COGNITO_AUTHORITY = Get-TfOutput cognito_authority
$env:VITE_COGNITO_CLIENT_ID = Get-TfOutput cognito_client_id
$env:VITE_COGNITO_DOMAIN    = Get-TfOutput cognito_domain

Write-Host "==> Building frontend"
Push-Location $frontend
try {
    npm run build
    if ($LASTEXITCODE -ne 0) { throw "npm run build failed." }
    if (Test-Path $zip) { Remove-Item $zip }
    # tar writes forward-slash paths, which Amplify needs (Compress-Archive in PS 5.1 does not).
    Push-Location dist
    try {
        tar -a -cf $zip *
        if ($LASTEXITCODE -ne 0) { throw "Creating dist.zip failed." }
    } finally { Pop-Location }
} finally { Pop-Location }

Write-Host "==> Uploading to Amplify app $appId ($Branch)"
$job = Invoke-Checked { aws amplify create-deployment --app-id $appId --branch-name $Branch } "create-deployment" |
    Out-String | ConvertFrom-Json
Invoke-Checked { curl.exe --fail --silent --show-error -T $zip $job.zipUploadUrl } "upload" | Out-Null
Invoke-Checked { aws amplify start-deployment --app-id $appId --branch-name $Branch --job-id $job.jobId } "start-deployment" | Out-Null

Write-Host -NoNewline "==> Deploying (job $($job.jobId))"
do {
    Start-Sleep -Seconds 5
    Write-Host -NoNewline "."
    $status = Invoke-Checked {
        aws amplify get-job --app-id $appId --branch-name $Branch --job-id $job.jobId --query job.summary.status --output text
    } "get-job"
} while ($status -in "PENDING", "PROVISIONING", "RUNNING", "CREATED")
Write-Host ""

if ($status -ne "SUCCEED") { throw "Deployment ended with status $status." }
Write-Host "==> Done: $url"
