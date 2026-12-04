<#
.SYNOPSIS
  Fetches the fx-vol secrets from AWS SSM Parameter Store (/fxvol/prod/*) and
  injects them into the current PowerShell session as environment variables.

.DESCRIPTION
  Single source of truth: AWS SSM. No .env is ever written to disk.
  The secrets live in RAM only, inside the shell session. Docker Compose
  then picks them up through the parent process env inheritance.

  Also composes DATABASE_URL, REDIS_URL, PYTHONPATH (non-secret derivable
  vars, not stored in SSM to avoid duplication).

.PARAMETER Profile
  AWS CLI profile to use. Default: fxvol-dev.

.PARAMETER Region
  AWS region. Default: eu-west-1.

.EXAMPLE
  .\scripts\ops\load_secrets.ps1
  .\scripts\ops\load_secrets.ps1 -Profile fxvol-dev
#>
param(
    [string]$Profile = 'fxvol-dev',
    [string]$Region = 'eu-west-1'
)

$ErrorActionPreference = 'Stop'

# 1. Check that the AWS profile is usable (valid SSO or working access keys)
$identity = $null
try {
    $identity = aws sts get-caller-identity --profile $Profile --output json 2>$null | ConvertFrom-Json
} catch {}
if (-not $identity) {
    Write-Host "AWS profile '$Profile' not usable." -ForegroundColor Red
    Write-Host "  - If SSO : run 'aws sso login --profile $Profile'" -ForegroundColor Yellow
    Write-Host "  - If static keys : check ~/.aws/credentials" -ForegroundColor Yellow
    throw "AWS authentication required"
}
Write-Host "==> AWS identity : $($identity.Arn)" -ForegroundColor DarkGray

# 2. Fetch all parameters in one request (get-parameters on an explicit
# list: the path itself does not need to be allowed in IAM, only the
# leaves arn:.../parameter/fxvol/prod/* -- which matches the current
# fxvol-dev policy).
$names = @(
    '/fxvol/prod/IB_USERID',
    '/fxvol/prod/IB_PASSWORD',
    '/fxvol/prod/DB_PASSWORD',
    '/fxvol/prod/VNC_PASSWORD',
    '/fxvol/prod/TRADING_MODE',
    '/fxvol/prod/FRED_API_KEY',
    # Auth boundary : load the same write-login as prod so local uses the same
    # password. AUTH_SALT/AUTH_USERNAME stay on the code defaults (fxvol/trader)
    # in both environments, so AUTH_PASSWORD_HASH is the only credential needed;
    # AUTH_SECRET is loaded too for cookie parity.
    '/fxvol/prod/AUTH_SECRET',
    '/fxvol/prod/AUTH_PASSWORD_HASH',
    # Redis auth (URL-safe chars only : embedded un-encoded in REDIS_URL).
    '/fxvol/prod/REDIS_PASSWORD',
    # Read-only analysis role on the prod database (fxvol_reader, SELECT only).
    # Optional: absent from SSM = the access is closed (docs/operations/runbooks.md section 5).
    '/fxvol/prod/DB_READONLY_PASSWORD'
)
$json = aws ssm get-parameters `
    --names $names `
    --with-decryption `
    --profile $Profile --region $Region `
    --output json
if ($LASTEXITCODE -ne 0) { throw "ssm get-parameters failed" }

$resp = $json | ConvertFrom-Json
$params = $resp.Parameters
if (-not $params -or $params.Count -eq 0) {
    throw "No parameters returned - create them via AWS console : https://eu-west-1.console.aws.amazon.com/systems-manager/parameters"
}
if ($resp.InvalidParameters -and $resp.InvalidParameters.Count -gt 0) {
    Write-Host "==> WARNING : parameters not found in SSM :" -ForegroundColor Yellow
    $resp.InvalidParameters | ForEach-Object { Write-Host "      - $_" -ForegroundColor Yellow }
}

# 3. Export as $env:*
$placeholders = @()
foreach ($p in $params) {
    $key = $p.Name -replace '^/fxvol/prod/', ''
    Set-Item -Path "Env:$key" -Value $p.Value
    if ($p.Value -eq 'PLACEHOLDER_TO_REPLACE') { $placeholders += $key }
}

# 4. Derived vars (non-secret but dependent on the secrets)
$env:DATABASE_URL = "postgresql+asyncpg://fxvol:$($env:DB_PASSWORD)@localhost:5433/fxvol"
# Falls back to the compose dev default when the SSM param is absent, so the
# local stack (requirepass fxvol-dev) stays reachable either way.
$redisPw = if ($env:REDIS_PASSWORD) { $env:REDIS_PASSWORD } else { 'fxvol-dev' }
$env:REDIS_URL = "redis://:$redisPw@localhost:6380/0"
$env:PYTHONPATH = "src"

# 5. Report
Write-Host "==> Loaded $($params.Count) secrets from SSM into shell env" -ForegroundColor Green
if ($placeholders.Count -gt 0) {
    Write-Host "==> WARNING : $($placeholders.Count) parameter(s) still hold the value PLACEHOLDER_TO_REPLACE :" -ForegroundColor Yellow
    $placeholders | ForEach-Object { Write-Host "      - $_" -ForegroundColor Yellow }
    Write-Host "    Edit the value via the AWS console :" -ForegroundColor Yellow
    Write-Host "    https://eu-west-1.console.aws.amazon.com/systems-manager/parameters" -ForegroundColor Yellow
}
