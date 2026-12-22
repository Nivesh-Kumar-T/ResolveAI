[CmdletBinding()]
param(
    [ValidateSet('Up', 'Config', 'Test', 'Down')]
    [string]$Mode = 'Up'
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
Push-Location -LiteralPath $projectRoot
try {
    if (!(Test-Path -LiteralPath '.env')) {
        if ($Mode -eq 'Down') { throw 'The project .env file is missing.' }
        Copy-Item -LiteralPath '.env.example' -Destination '.env'
        Write-Host 'Created .env from the local development template.'
    }
    switch ($Mode) {
        'Up' { docker compose up --build --wait }
        'Config' { docker compose --profile test --profile testbed --profile ml --profile knowledge --profile demo --profile tools config --quiet }
        'Test' { docker compose --profile test run --build --rm smoke }
        'Down' { docker compose --profile test --profile testbed --profile ml --profile knowledge --profile demo --profile tools down }
    }
    if ($LASTEXITCODE -ne 0) { throw "Docker Compose exited with code $LASTEXITCODE." }
}
finally {
    Pop-Location
}
