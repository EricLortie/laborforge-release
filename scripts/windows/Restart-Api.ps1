Param(
    [string]$ComposeFile = "docker\\docker-compose.dev.yml"
)

Write-Host "Recreating API container..."
& docker compose -f $ComposeFile up -d --force-recreate api
Write-Host "API container recreated."








