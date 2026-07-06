param(
  [Parameter(Mandatory=$true)][string]$ProjectId,
  [Parameter(Mandatory=$true)][string]$Zone,
  [Parameter(Mandatory=$true)][string]$RepoUrl,
  [string]$RepoRef = "main",
  [string]$InstanceName = "laborforge-prod",
  [string]$MachineType = "e2-standard-4",
  [string]$NetworkTag = "laborforge-prod",
  [string]$SshSourceRanges = "0.0.0.0/0"
)

$ErrorActionPreference = "Stop"

function Require-File($Path, $Hint) {
  if (-not (Test-Path $Path)) {
    Write-Error "[X] Missing $Path. $Hint"
    exit 2
  }
}

Require-File "docker/.env" "Copy docker/env.template -> docker/.env and set real values."
Require-File "config/api_keys.yaml" "Copy config/api_keys_template.yaml -> config/api_keys.yaml and set real values."

# Mount gcloud creds into the container.
# Windows gcloud stores creds under %APPDATA%\gcloud by default.
$gcloudDir = Join-Path $env:APPDATA "gcloud"
if (-not (Test-Path $gcloudDir)) {
  Write-Error "[X] Could not find gcloud config directory at: $gcloudDir. Install gcloud and run 'gcloud auth login' first."
  exit 2
}

$repoRoot = (Resolve-Path ".").Path
$image = "google/cloud-sdk:slim"

Write-Host "[i] Running deploy via $image (using your mounted gcloud credentials)..."

docker run --rm -it `
  -v "${gcloudDir}:/root/.config/gcloud" `
  -v "${repoRoot}:/workspace" `
  -w /workspace `
  -e "PROJECT_ID=$ProjectId" `
  -e "ZONE=$Zone" `
  -e "INSTANCE_NAME=$InstanceName" `
  -e "MACHINE_TYPE=$MachineType" `
  -e "NETWORK_TAG=$NetworkTag" `
  -e "REPO_URL=$RepoUrl" `
  -e "REPO_REF=$RepoRef" `
  -e "SSH_SOURCE_RANGES=$SshSourceRanges" `
  $image bash scripts/deploy/gcp/deploy.sh



